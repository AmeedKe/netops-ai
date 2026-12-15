"""Synthetic device repository and diagnostics shared by the editor and assistant."""

from datetime import UTC, datetime, timedelta
from time import monotonic

from pydantic import BaseModel, Field

from netops_ai.backend.analysis import WINDOW, analyze
from netops_ai.backend.dashboard import InventoryItem, Overview, Sample
from netops_ai.backend.schemas import Analysis, DiagnosticRequest, RunRead
from netops_ai.backend.service import UnsupportedDiagnostic
from netops_ai.backend.simulation import Lab, Node, Scenario, scenario
from netops_ai.network import ALLOWED_DIAGNOSTIC_COMMANDS


class Finding(BaseModel):
    device_id: str
    completed_at: datetime
    summary: str
    run_ids: list[int]


class Snapshot(BaseModel):
    lab: Lab
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    records: list[RunRead] = Field(default_factory=list, max_length=50)
    findings: list[Finding] = Field(default_factory=list, max_length=10)
    sequence: int = 0

    def configure(self, lab: Lab) -> None:
        retained = {
            n.id for n in lab.nodes if (old := self.lab.node(n.id)) and old.platform == n.platform
        }
        self.records = [r for r in self.records if r.device_id in retained]
        self.findings = [f for f in self.findings if f.device_id in retained]
        self.lab = lab

    def reset(self, name: Scenario) -> None:
        self.lab = scenario(name)
        self.records = []
        self.findings = []
        self.created_at = datetime.now(UTC)
        if name != "empty":
            for kind in ("tcp", "dns", "icmp", "ssh"):
                self.run(
                    "h2",
                    DiagnosticRequest(
                        diagnostic_type=kind, command="uptime" if kind == "ssh" else None
                    ),
                )

    @property
    def repository(self) -> "Snapshot":
        return self

    def recent(self, device_id: str) -> list[RunRead] | None:
        if not self.lab.node(device_id):
            return None
        return [r for r in self.records if r.device_id == device_id][:20]

    def report(self, device_id: str) -> Analysis:
        report = analyze(self.recent(device_id) or [])
        self.findings.insert(
            0,
            Finding(
                device_id=device_id,
                completed_at=datetime.now(UTC),
                summary=report.summary,
                run_ids=[r.run_id for r in report.evidence],
            ),
        )
        del self.findings[10:]
        return report

    def device(self, device_id: str) -> InventoryItem | None:
        node = self.lab.node(device_id)
        return self.item(node) if node else None

    def item(self, node: Node) -> InventoryItem:
        facts = next(
            (
                r
                for r in self.records
                if r.device_id == node.id
                and r.completed_at >= datetime.now(UTC) - WINDOW
                and r.diagnostic_type != "dns"
                and r.status != "auth_error"
            ),
            None,
        )
        state = "unknown"
        if facts:
            state = "reachable" if facts.status in ("success", "partial_loss") else "unconfirmed"
        return InventoryItem(
            device_id=node.id,
            host=str(node.ip),
            port=22,
            platform=node.platform,
            created_at=self.created_at,
            ssh_commands=list(ALLOWED_DIAGNOSTIC_COMMANDS[node.platform]),
            supports_icmp=True,
            reachability=state,
            evidence_id=facts.run_id if facts else None,
        )

    def summary(self, hours: int, device_id: str | None) -> Overview:
        since = datetime.now(UTC) - timedelta(hours=hours)
        runs = [
            r
            for r in self.records
            if r.completed_at >= since and (not device_id or r.device_id == device_id)
        ]
        points = [
            Sample(
                run_id=r.run_id,
                device_id=r.device_id,
                completed_at=r.completed_at,
                diagnostic_type=r.diagnostic_type,
                latency_ms=r.result.get("avg_rtt_ms", r.result.get("connection_time_ms")),
                loss_percent=r.result.get("packet_loss_percent"),
            )
            for r in reversed(runs)
            if r.diagnostic_type in ("icmp", "tcp")
        ]
        ok = sum(r.status == "success" for r in runs)
        return Overview(
            devices=[self.item(n) for n in self.lab.nodes],
            samples=points,
            successful=ok,
            unsuccessful=len(runs) - ok,
            provider_enabled=False,
        )

    def run(
        self, device_id: str, request: DiagnosticRequest, *, deadline: float | None = None
    ) -> RunRead | None:
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError
        target = self.lab.node(device_id)
        if not target:
            return None
        if not self.lab.running or (
            request.command and request.command not in ALLOWED_DIAGNOSTIC_COMMANDS[target.platform]
        ):
            raise UnsupportedDiagnostic
        now = datetime.now(UTC)
        uptime = max(0, int((now - self.created_at).total_seconds() // 60))
        status, result = self.lab.probe(target, request, uptime)
        result.update(simulated=True, source=self.lab.source, target=str(target.ip))
        self.sequence += 1
        record = RunRead(
            run_id=self.sequence,
            device_id=device_id,
            diagnostic_type=request.diagnostic_type,
            status=status,
            result=result,
            duration_ms=result.get("connection_time_ms") or result.get("avg_rtt_ms") or 0,
            started_at=now,
            completed_at=now,
        )
        self.records.insert(0, record)
        del self.records[50:]
        retained = {r.run_id for r in self.records}
        self.findings = [f for f in self.findings if retained.issuperset(f.run_ids)]
        return record
