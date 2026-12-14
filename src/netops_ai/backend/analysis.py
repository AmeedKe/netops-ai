"""Offline inference over a single registered device's diagnostic history."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Network
from math import isfinite

from netops_ai.backend.schemas import (
    Analysis,
    Confidence,
    Hypothesis,
    Observation,
    RunRead,
    Severity,
)
from netops_ai.network import DiagnosticCommand

WINDOW = timedelta(minutes=15)
HIGH_LATENCY_MS = 100

# The only diagnostic text admitted to an explanation comes from local templates.
_OBSERVATIONS = {
    "tcp": {
        "success": "TCP connection succeeded.",
        "connection_refused": "TCP connection was refused.",
        "timeout": "TCP connection timed out.",
        "network_error": "TCP reported a network error.",
        "dns_error": "Name resolution failed during TCP connection.",
    },
    "dns": {
        "success": "Name resolution succeeded.",
        "dns_error": "Name resolution failed.",
        "network_error": "The resolver reported a network error.",
        "timeout": "Name resolution timed out.",
    },
    "icmp": {
        "success": "ICMP replies were received.",
        "partial_loss": "Only some ICMP probes received replies.",
        "no_reply": "No ICMP replies were received.",
        "timeout": "The ICMP check timed out.",
    },
    "ssh": {
        "success": "SSH command succeeded.",
        "auth_error": "SSH authentication failed.",
        "host_key_error": "SSH host-key verification failed.",
        "connection_error": "SSH connection failed.",
        "timeout": "SSH timed out.",
        "command_failed": "The SSH diagnostic command failed.",
        "configuration_error": "Local SSH settings are incomplete.",
    },
}


def _metric(value: object, maximum: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if 0 <= value <= maximum and isfinite(value):
        return float(value)
    return None


class _Report:
    def __init__(self) -> None:
        self.facts: dict[int, Observation] = {}
        self.causes: list[Hypothesis] = []
        self.missing: list[str] = []
        self.conflict = False

    def observe(self, run: RunRead, detail: str = "") -> None:
        existing = self.facts.get(run.run_id)
        text = existing.observation if existing else _OBSERVATIONS[run.diagnostic_type][run.status]
        self.facts[run.run_id] = Observation(
            run_id=run.run_id,
            completed_at=run.completed_at,
            observation=(text + " " + detail).strip(),
        )

    def suspect(
        self,
        cause: str,
        step: str,
        *runs: RunRead,
        severity: Severity = "warning",
        confidence: Confidence = "medium",
    ) -> None:
        for run in runs:
            if run.run_id not in self.facts:
                self.observe(run)
        self.causes.append(
            Hypothesis(
                cause=cause,
                evidence_ids=list(dict.fromkeys(r.run_id for r in runs)),
                confidence=confidence,
                severity=severity,
                recommended_step=step,
            )
        )

    def conflicting(self, message: str) -> None:
        self.conflict = True
        self.missing.append(message)

    def finish(self) -> Analysis:
        severity: Severity = "info" if self.facts else "unknown"
        confidence: Confidence = "low"
        if self.causes:
            self.causes.sort(key=lambda c: c.severity == "high", reverse=True)
            first = self.causes[0]
            severity = first.severity
            confidence = first.confidence
            summary = first.cause
        elif not self.facts:
            summary = "Insufficient recent diagnostic evidence."
        elif self.missing:
            summary = "Available evidence is incomplete. A current fault cannot be established."
        else:
            summary = "No failure identified in the recent checks. Other paths remain unverified."
        if self.conflict:
            confidence = "low"
            for cause in self.causes:
                cause.confidence = "low"
            summary = "Results differ across checks or over time. " + summary
        steps = [cause.recommended_step for cause in self.causes]
        if self.missing:
            steps.append("Review the missing evidence before drawing a conclusion.")
        return Analysis(
            summary=summary,
            severity=severity,
            confidence=confidence,
            conflicting_evidence=self.conflict,
            evidence=sorted(self.facts.values(), key=lambda fact: fact.completed_at, reverse=True),
            possible_root_causes=self.causes,
            recommended_steps=list(dict.fromkeys(steps)),
            missing_information=list(dict.fromkeys(self.missing)),
        )


def _connectivity(report: _Report, latest: dict[str, RunRead]) -> None:
    dns, tcp, ping, ssh = (latest.get(kind) for kind in ("dns", "tcp", "icmp", "ssh"))
    failures = [r for r in (dns, tcp) if r and r.status == "dns_error"]
    if failures:
        if dns and dns.status == "success":
            report.conflicting("Check whether name resolution was intermittent.")
        report.suspect(
            "A missing DNS record or resolver problem may prevent name resolution.",
            "Verify the registered hostname, resolver availability and expected DNS records.",
            *failures,
        )
    if dns and dns.status in {"network_error", "timeout"}:
        report.suspect(
            "The name resolver may be unavailable.",
            "Check connectivity to the configured resolver and its response time.",
            dns,
        )
    if tcp and tcp.status == "connection_refused":
        report.suspect(
            "The service may be stopped or a policy may actively reject the connection.",
            "Check the listener on the registered port and review access policy.",
            tcp,
        )
    if ssh:
        if ssh.status == "host_key_error":
            report.suspect(
                "The server identity may have changed or the trusted key may be missing.",
                "Verify the server fingerprint through a trusted channel before reconnecting.",
                ssh,
                severity="high",
            )
        elif ssh.status == "auth_error":
            report.suspect(
                "The selected credential or account policy may prevent SSH access.",
                "Verify the credential reference and account permissions with the administrator.",
                ssh,
            )
        elif ssh.status == "configuration_error":
            report.missing.append("Valid local SSH settings and a trusted host key are required.")
        elif ssh.status == "command_failed":
            report.missing.append("Check platform support and read-only command permissions.")

    contact = [
        r
        for r in (tcp, ssh)
        if r and r.status in {"success", "auth_error", "host_key_error", "connection_refused"}
    ]
    unreachable = [
        r for r in (tcp, ssh) if r and r.status in {"network_error", "connection_error", "timeout"}
    ]
    silent = ping if ping and ping.status in {"no_reply", "timeout"} else None
    if silent and not contact and unreachable:
        report.suspect(
            "A path outage, filtering or an unavailable device could explain multiple failures.",
            "Check the management path, routing and device availability from a trusted location.",
            silent,
            *unreachable,
            severity="high",
        )
    else:
        if silent:
            if contact:
                report.conflicting("Transport contact was observed despite ICMP silence.")
            else:
                report.missing.append("A transport check is needed to assess device reachability.")
            report.suspect(
                "ICMP may be filtered or the return path may be unavailable.",
                "Check ICMP policy and compare with a transport-level check.",
                silent,
                *contact,
                confidence="low",
            )
        if unreachable:
            if contact:
                report.conflicting(
                    "Confirm transport availability at the same time as the failure."
                )
            report.suspect(
                "Filtering, a slow service or a path problem may interrupt the connection.",
                "Review connection timing, the service listener and the network path.",
                *unreachable,
                *contact,
                confidence="low",
            )

    if ping and ping.status in {"success", "partial_loss"}:
        loss = _metric(ping.result.get("packet_loss_percent"), 100)
        latency = _metric(ping.result.get("avg_rtt_ms"), 600_000)
        if loss == 100 or (ping.status == "partial_loss" and loss == 0):
            report.conflicting("The ICMP status and loss percentage disagree.")
            return
        details = []
        if loss is not None:
            details.append(f"Packet loss was {loss:g}%.")
        if latency is not None:
            details.append(f"Mean latency was {latency:g} ms.")
        report.observe(ping, " ".join(details))
        if ping.status == "partial_loss" or loss:
            report.suspect(
                "Congestion, link errors or ICMP rate limiting may cause packet loss.",
                "Review interface error counters and compare loss over time.",
                ping,
            )
        if latency is not None and latency >= HIGH_LATENCY_MS:
            report.suspect(
                "Path delay or congestion may explain elevated round-trip time.",
                "Compare latency with the normal baseline for this path.",
                ping,
                confidence="low",
            )


def _rows(run: RunRead, key: str) -> list[dict]:
    rows = run.result.get(key)
    if (
        run.status != "success"
        or run.result.get("truncated") is not False
        or run.result.get("parse_status") not in ("partial", "parsed")
        or not isinstance(rows, list)
        or not 1 <= len(rows) <= 64
        or not all(isinstance(row, dict) for row in rows)
    ):
        return []
    return rows


def _default_present(run: RunRead) -> bool | None:
    rows = _rows(run, "routes")
    if run.result.get("parse_status") != "parsed" or not rows:
        return None
    try:
        networks = [
            IPv4Network(r["destination"])
            for r in rows
            if isinstance(r.get("destination"), str) and isinstance(r.get("interface"), str)
        ]
    except ValueError:
        return None
    if len(networks) != len(rows):
        return None
    return any(network.prefixlen == 0 for network in networks)


def _ssh_snapshots(report: _Report, ssh_runs: list[RunRead]) -> None:
    # Compare only like commands. A partial snapshot cannot establish absence.
    groups: dict[str, list[RunRead]] = {}
    for run in ssh_runs:
        command = run.result.get("command")
        if isinstance(command, str) and command in tuple(DiagnosticCommand):
            groups.setdefault(command, []).append(run)
    for group in groups.values():
        run = group[0]
        if run.status != "success":
            continue
        report.observe(run)
        if run.result.get("truncated") or run.result.get("parse_status") != "parsed":
            report.missing.append(
                "A complete SSH snapshot is missing (legacy, unsupported or unrecognized output)."
            )

    interfaces = [
        runs[0] for key, runs in groups.items() if key in {"interfaces", "interface_addresses"}
    ]
    down: dict[str, RunRead] = {}
    seen: dict[str, bool] = {}
    no_carrier: set[int] = set()
    for run in interfaces:
        for row in _rows(run, "interfaces"):
            name = row.get("name")
            if not isinstance(name, str) or name == "lo":
                continue
            state = row.get("oper_status")
            if state not in ("up", "down", "lowerlayerdown"):
                continue
            failed = state != "up"
            if name in seen:
                if seen[name] != failed:
                    report.conflicting(
                        "Interface snapshots disagree. Confirm the latest link state."
                    )
                continue
            seen[name] = failed
            if failed:
                down[name] = run
                if row.get("admin_status") == "up":
                    no_carrier.add(run.run_id)
    for run in interfaces:
        if run in down.values():
            if run.run_id in no_carrier:
                report.observe(run, "An enabled interface reported an operational down state.")
                cause = "An enabled link may have lost carrier or peer connectivity."
            else:
                report.observe(run, "At least one non-loopback interface reported a down state.")
                cause = "A disabled or disconnected interface may affect traffic."
            report.suspect(
                cause,
                "Confirm which interfaces should be active and inspect peer and carrier state.",
                run,
                confidence="low",
            )
            report.missing.append("Expected interface usage is unknown.")

    routes = groups.get("routing_table", [])
    if not routes:
        return
    current = routes[0]
    rows = _rows(current, "routes")
    if not rows:
        return
    broken = next(
        (
            down[r["interface"]]
            for r in rows
            if isinstance(r.get("interface"), str) and r["interface"] in down
        ),
        None,
    )
    link_down = any(r.get("link_down") is True for r in rows)
    if broken or link_down:
        report.observe(current, "A route references a link reported down.")
        report.suspect(
            "A down egress interface may interrupt routed traffic.",
            "Verify route selection and the egress interface serving the affected destination.",
            current,
            *([broken] if broken else []),
        )
    if len(routes) > 1 and routes[1].completed_at < current.completed_at:
        previous = routes[1]
        if _default_present(current) is False and _default_present(previous) is True:
            report.observe(previous, "An IPv4 default route was present.")
            report.observe(current, "The latest IPv4 table lacks the earlier default route.")
            report.suspect(
                "Removal of the default route may affect destinations without specific routes.",
                "Confirm whether the previous default route is still expected.",
                previous,
                current,
            )


def analyze(runs: list[RunRead], now: datetime | None = None) -> Analysis:
    """Analyze newest-first records from one device. No network or database access."""
    report = _Report()
    now = now or datetime.now(UTC)
    recent = [r for r in runs[:20] if now - WINDOW <= r.completed_at <= now]
    if not recent:
        report.missing.append(
            "No checks in the last 15 minutes." if runs else "No diagnostics yet."
        )
        return report.finish()

    latest: dict[str, RunRead] = {}
    for run in recent:
        kind = run.diagnostic_type
        if run.status not in _OBSERVATIONS.get(kind, {}):
            report.missing.append("Some diagnostic outcomes could not be interpreted.")
            continue
        if kind not in latest:
            latest[kind] = run
            report.observe(run)
        elif (latest[kind].status == "success") != (run.status == "success"):
            report.observe(run)
            report.conflicting("Recent results changed. Confirm whether the symptom persists.")
    _connectivity(report, latest)
    _ssh_snapshots(report, [r for r in recent if r.diagnostic_type == "ssh"])
    return report.finish()
