"""A single request owns its tool budget, registered target and live permission."""

import re
from enum import StrEnum
from time import monotonic
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from netops_ai.assistant.knowledge import Chunk, KnowledgeIndex, terms
from netops_ai.backend.analysis import analyze
from netops_ai.backend.schemas import Analysis, DeviceRead, DiagnosticRequest, RunRead
from netops_ai.backend.service import Busy, DiagnosticService, UnsupportedDiagnostic
from netops_ai.network import ConnectionStatus, DiagnosticCommand, PingStatus, SshStatus

if TYPE_CHECKING:
    from netops_ai.backend.virtual import Snapshot

MAX_CALLS = 5
_SAFE_STATUSES = {s.value for group in (ConnectionStatus, PingStatus, SshStatus) for s in group}
_SAFE_STATUSES.update({"configuration_error", "execution_error"})


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=512)
    device_id: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._~-]+$"
    )
    allow_live_diagnostics: StrictBool = False


class Tool(StrEnum):
    DEVICE = "get_device"
    HISTORY = "get_diagnostic_history"
    SEARCH = "search_knowledge"
    ANALYZE = "analyze_device"
    TCP = "run_tcp_check"
    DNS = "run_dns_check"
    ICMP = "run_icmp_check"
    SSH = "run_ssh_diagnostic"


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Focus = Literal[
    "general", "tcp", "dns", "ping", "ssh", "interface", "route", "sonic", "docker", "containerlab"
]


class Search(Arguments):
    focus: Focus | Literal["observations"] = "general"


class SSH(Arguments):
    command: DiagnosticCommand


# Device ID, search text and authorization come exclusively from ChatRequest.
REGISTRY: dict[Tool, type[Arguments]] = {
    Tool.DEVICE: Arguments,
    Tool.HISTORY: Arguments,
    Tool.SEARCH: Search,
    Tool.ANALYZE: Arguments,
    Tool.TCP: Arguments,
    Tool.DNS: Arguments,
    Tool.ICMP: Arguments,
    Tool.SSH: SSH,
}
LIVE = {Tool.TCP: "tcp", Tool.DNS: "dns", Tool.ICMP: "icmp", Tool.SSH: "ssh"}


class ToolOutcome(BaseModel):
    name: Tool
    outcome: str
    run_id: int | None = None


class ToolDenied(Exception):
    """Invalid arguments, exhausted budget or action outside the request scope."""


class UnknownDevice(Exception):
    pass


def validate_call(name: str, arguments: dict[str, object]) -> tuple[Tool, Arguments]:
    if not isinstance(name, str) or not isinstance(arguments, dict):
        raise ToolDenied
    try:
        tool = Tool(name)
        return tool, REGISTRY[tool].model_validate(arguments)
    except (ValueError, KeyError):
        raise ToolDenied from None


_LIVE_REQUESTS = {
    "tcp": Tool.TCP,
    "tcp connectivity": Tool.TCP,
    "tcp connection": Tool.TCP,
    "dns": Tool.DNS,
    "dns resolution": Tool.DNS,
    "dns lookup": Tool.DNS,
    "icmp": Tool.ICMP,
    "ping": Tool.ICMP,
    "icmp ping": Tool.ICMP,
}
Call = tuple[Tool, dict[str, object]]


def _requested_check(request: ChatRequest) -> Call | None:
    """Require an unambiguous, whole-question request, independent of model output."""
    text = " ".join(request.question.lower().rstrip("?.!").replace("_", " ").split())
    text = re.sub(r"^(?:(?:can|could) you )?(?:please )?", "", text)
    text = re.sub(r" (?:on|for) (?:this|the) device$", "", text)
    if request.device_id:
        suffix = re.escape(request.device_id.lower().replace("_", " "))
        text = re.sub(rf" (?:on |for ){suffix}$", "", text)
        if text == "ping " + request.device_id.lower().replace("_", " "):
            text = "ping"
    if text in {"ping", "ping this device", "ping the device"}:
        return Tool.ICMP, {}
    match = re.fullmatch(
        r"(?:run|check|test|perform) (?:a |an )?(.+?)(?: check| diagnostic)?", text
    )
    if not match:
        return None
    action = match[1]
    if action in _LIVE_REQUESTS:
        return _LIVE_REQUESTS[action], {}
    for command in DiagnosticCommand:
        if action == "ssh " + command.value.replace("_", " "):
            return Tool.SSH, {"command": command.value}
    return None


class ToolSession:
    def __init__(
        self,
        request: ChatRequest,
        service: "DiagnosticService | Snapshot",
        index: KnowledgeIndex,
        deadline: float,
    ) -> None:
        self.request = request
        self.requested = _requested_check(request)
        self.service = service
        self.index = index
        self.deadline = deadline
        self.outcomes: list[ToolOutcome] = []
        self.device: DeviceRead | None = None
        self.history: list[RunRead] | None = None
        self.analysis: Analysis | None = None
        self.tcp_mismatch: RunRead | None = None
        self.matches: list[Chunk] = []
        self.live: RunRead | None = None
        self._calls = 0
        self._attempted_live = False

    def _contradicted_tcp(self) -> RunRead | None:
        if not self.analysis or not self.history:
            return None
        question = terms(self.request.question)
        if "tcp" not in question and question.intersection({"dns", "ssh", "ping"}):
            return None
        # A previous failure may still be in the evidence after a successful retry.
        latest = next((r for r in self.history if r.diagnostic_type == "tcp"), None)
        if not latest or not any(f.run_id == latest.run_id for f in self.analysis.evidence):
            return None
        if latest.status == "timeout" and "refusal" in question:
            return latest
        if latest.status == "connection_refused" and "timeout" in question:
            return latest
        return None

    def invoke(self, name: str, arguments: dict[str, object]) -> None:
        if monotonic() >= self.deadline:
            raise TimeoutError
        if self._calls >= MAX_CALLS:
            raise ToolDenied
        self._calls += 1
        tool, args = validate_call(name, arguments)
        result = ToolOutcome(name=tool, outcome="ok")
        device_id = self.request.device_id
        if tool == Tool.SEARCH and isinstance(args, Search):
            query = self.request.question
            if self.tcp_mismatch:
                query = "TCP timeout" if self.tcp_mismatch.status == "timeout" else "TCP refusal"
            elif self.analysis and (
                self.live
                or args.focus == "observations"
                or not terms(query).intersection(get_args(Focus))
            ):
                # Use only local Phase 8 observations to refine the search.
                facts = self.analysis.evidence
                if self.analysis.possible_root_causes and not self.live:
                    ids = self.analysis.possible_root_causes[0].evidence_ids
                    facts = [fact for fact in facts if fact.run_id in ids]
                query = " ".join([f.observation for f in facts[:2]] + [query])
            self.matches = self.index.search(query, "tcp" if self.tcp_mismatch else args.focus)
            if not self.matches:
                result.outcome = "no_match"
        elif not device_id:
            raise ToolDenied
        elif tool == Tool.DEVICE:
            self.device = self.service.repository.device(device_id)
            if self.device is None:
                raise UnknownDevice
        elif self.device is None or self.device.device_id != device_id:
            raise ToolDenied
        elif tool == Tool.HISTORY:
            self.history = self.service.repository.recent(device_id)
            if self.history is None:
                raise UnknownDevice
            if not self.history:
                result.outcome = "empty"
        elif tool == Tool.ANALYZE and self.history is not None:
            self.analysis = analyze(self.history)
            self.tcp_mismatch = self._contradicted_tcp()
            if not self.analysis.evidence:
                result.outcome = "insufficient_evidence"
        elif tool in LIVE:
            if (
                not self.request.allow_live_diagnostics
                or self._attempted_live
                or self.requested != (tool, arguments)
            ):
                raise ToolDenied
            self._attempted_live = True
            diagnostic = DiagnosticRequest(
                diagnostic_type=LIVE[tool], command=args.command if isinstance(args, SSH) else None
            )
            try:
                self.live = self.service.run(device_id, diagnostic, deadline=self.deadline)
            except Busy:
                result.outcome = "busy"
            except UnsupportedDiagnostic:
                result.outcome = "unsupported"
            else:
                if self.live is None:
                    raise UnknownDevice
                result.run_id = self.live.run_id
                status = self.live.status
                result.outcome = status if status in _SAFE_STATUSES else "unrecognized"
        else:
            raise ToolDenied
        self.outcomes.append(result)
