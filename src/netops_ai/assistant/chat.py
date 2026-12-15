"""A single planning round, local execution and an evidence-only response."""

import asyncio
from time import monotonic
from typing import TYPE_CHECKING, Literal, Protocol, get_args

from pydantic import BaseModel, Field

from netops_ai.assistant.knowledge import Citation, KnowledgeIndex, terms
from netops_ai.assistant.tools import (
    MAX_CALLS,
    Call,
    ChatRequest,
    Focus,
    Search,
    Tool,
    ToolOutcome,
    ToolSession,
    validate_call,
)
from netops_ai.backend.schemas import Observation
from netops_ai.backend.service import DiagnosticService

if TYPE_CHECKING:
    from netops_ai.backend.virtual import Snapshot

BUDGET_SECONDS = 30
_PLANNING_SECONDS = 5


class Planner(Protocol):
    def choose_tool(
        self, topics: list[str], tools: list[dict]
    ) -> tuple[str, dict[str, object]]: ...


class ChatResponse(BaseModel):
    answer: str = Field(max_length=3000)
    source: Literal["deterministic", "llm_assisted"]
    evidence: list[Observation] = Field(max_length=20)
    citations: list[Citation] = Field(max_length=3)
    executed_tools: list[ToolOutcome] = Field(max_length=MAX_CALLS)
    recommendations: list[str] = Field(max_length=5)
    limitations: list[str] = Field(max_length=8)


def _function(tool: Tool, options: dict[str, list[str]]) -> dict:
    properties = {k: {"type": "string", "enum": values} for k, values in options.items()}
    return {
        "type": "function",
        "function": {
            "name": tool.value,
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            },
        },
    }


async def _select(planner: Planner, topics: list[str], live: Call | None, has_device: bool) -> Call:
    # Offer only choices permitted for this turn. No user text or device data leaves here.
    if live:
        tool, args = live
        offers = [_function(tool, {key: [str(value)] for key, value in args.items()})]
    else:
        offers = [_function(Tool.SEARCH, {"focus": topics or ["general"]})]
        if has_device:
            offers.append(_function(Tool.ANALYZE, {}))
    async with asyncio.timeout(_PLANNING_SECONDS):
        name, args = await asyncio.to_thread(planner.choose_tool, topics, offers)
    selected, validated = validate_call(name, args)
    if live:
        if (selected, args) == live:
            return live
    elif selected == Tool.ANALYZE and has_device:
        return selected, {}
    elif isinstance(validated, Search) and args.get("focus") in (topics or ["general"]):
        return selected, {"focus": validated.focus}
    raise ValueError("Proposal outside the allowed choices")


def _response(session: ToolSession, assisted: bool, notes: list[str]) -> ChatResponse:
    parts: list[str] = []
    steps: list[str] = []
    evidence: list[Observation] = []
    for call in session.outcomes:
        if call.run_id is not None:
            parts.append(f"Run #{call.run_id} returned {call.outcome}.")
        elif call.outcome in {"busy", "unsupported"}:
            notes.append(f"The requested check was {call.outcome}. No new result was recorded.")
    report = session.analysis
    if report:
        evidence = report.evidence
        if tcp := session.tcp_mismatch:
            if tcp.status == "timeout":
                parts.append(
                    f"Run #{tcp.run_id} recorded a TCP timeout. "
                    "The attempt expired without an explicit connection refusal."
                )
            else:
                parts.append(
                    f"Run #{tcp.run_id} recorded a TCP connection refusal. "
                    "The attempt was explicitly rejected before the timeout."
                )
        if report.possible_root_causes:
            ids = ", ".join(f"#{i}" for i in report.possible_root_causes[0].evidence_ids)
            parts.append(f"Based on {ids} — {report.summary}")
        else:
            parts.append(report.summary)
        steps.extend(report.recommended_steps)
        notes.extend(report.missing_information)
    else:
        notes.append("General guidance only. No registered device was selected.")
    if session.matches and report:
        parts.append("General guidance follows.")
    for chunk in session.matches:
        parts.append(f"{chunk.text} [{chunk.citation.id}]")
        steps.append(f"{chunk.step} [{chunk.citation.id}]")
    if not session.matches:
        notes.append("No relevant local reference was found.")
    return ChatResponse(
        answer=" ".join(parts) or "Ask about a network symptom or a supported lab procedure.",
        source="llm_assisted" if assisted else "deterministic",
        evidence=evidence,
        citations=[chunk.citation for chunk in session.matches],
        executed_tools=session.outcomes,
        recommendations=list(dict.fromkeys(steps))[:5],
        limitations=list(dict.fromkeys(notes))[:8],
    )


async def chat(
    request: ChatRequest,
    service: "DiagnosticService | Snapshot",
    index: KnowledgeIndex,
    planner: Planner | None,
) -> ChatResponse:
    deadline = monotonic() + BUDGET_SECONDS
    session = ToolSession(request, service, index, deadline)
    notes: list[str] = []
    async with asyncio.timeout(BUDGET_SECONDS):
        if request.device_id:
            await asyncio.to_thread(session.invoke, Tool.DEVICE, {})
        requested = session.requested
        live = requested if request.allow_live_diagnostics and session.device else None
        if requested and not live:
            notes.append(
                "A live check requires a registered device and allow_live_diagnostics=true."
            )
        if request.allow_live_diagnostics and not requested:
            notes.append("No unambiguous live check was requested. No diagnostic was started.")

        topics = sorted(terms(request.question) & set(get_args(Focus)))
        assisted = False
        primary: Call = live or (Tool.SEARCH, {})
        if planner and (topics or live):
            try:
                primary = await _select(planner, topics, live, session.device is not None)
                assisted = True
            except Exception:
                notes.append(
                    "The optional planner was unavailable or invalid. Local rules were used."
                )

        if live:
            await asyncio.to_thread(session.invoke, *primary)
        if session.device:
            await asyncio.to_thread(session.invoke, Tool.HISTORY, {})
            session.invoke(Tool.ANALYZE, {})
        if primary[0] == Tool.SEARCH:
            session.invoke(*primary)
        else:
            session.invoke(Tool.SEARCH, {"focus": "observations"})
        if monotonic() >= deadline:
            raise TimeoutError
        return _response(session, assisted, notes)
