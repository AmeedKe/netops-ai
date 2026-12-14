"""Evidence correlation tests with a fixed clock and synthetic diagnostic history."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from netops_ai.backend.analysis import analyze
from netops_ai.backend.schemas import RunRead

NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


def record(pk: int, kind: str, status: str, *, minutes: int = 0, **result: Any) -> RunRead:
    at = NOW - timedelta(minutes=minutes)
    return RunRead.model_validate(
        {
            "id": pk,
            "device": {"device_id": "alpha"},
            "diagnostic_type": kind,
            "status": status,
            "result": result,
            "duration_ms": 100,
            "started_at": at - timedelta(milliseconds=100),
            "completed_at": at,
        }
    )


@pytest.mark.parametrize(
    ("kind", "status", "phrase"),
    [
        ("dns", "dns_error", "DNS record"),
        ("tcp", "dns_error", "DNS record"),
        ("tcp", "timeout", "slow service"),
        ("tcp", "connection_refused", "service may be stopped"),
        ("ssh", "auth_error", "credential"),
        ("ssh", "host_key_error", "trusted key"),
        ("ssh", "connection_error", "path problem"),
        ("icmp", "no_reply", "ICMP may be filtered"),
    ],
)
def test_observations_and_hypotheses_are_distinct(kind: str, status: str, phrase: str) -> None:
    result = analyze([record(5, kind, status, error="sensitive")], NOW)
    assert result.evidence[0].run_id == 5
    assert phrase in result.possible_root_causes[0].cause
    assert result.possible_root_causes[0].evidence_ids == [5]
    assert result.recommended_steps
    assert "sensitive" not in result.model_dump_json()
    if status == "host_key_error":
        assert result.severity == "high"
        assert "trusted channel" in result.recommended_steps[0]


def test_name_resolution_failures_correlate() -> None:
    result = analyze([record(8, "tcp", "dns_error"), record(7, "dns", "dns_error")], NOW)
    assert len(result.possible_root_causes) == 1
    assert set(result.possible_root_causes[0].evidence_ids) == {7, 8}


def test_correlated_outage_is_a_hypothesis() -> None:
    result = analyze([record(2, "tcp", "timeout"), record(1, "icmp", "no_reply")], NOW)
    assert result.severity == "high" and result.confidence == "medium"
    assert set(result.possible_root_causes[0].evidence_ids) == {1, 2}
    assert "could explain" in result.summary


def test_icmp_silence_with_tcp_contact() -> None:
    result = analyze([record(2, "tcp", "success"), record(1, "icmp", "no_reply")], NOW)
    assert result.conflicting_evidence and result.confidence == "low"
    assert "filtered" in result.summary
    assert "outage" not in result.summary
    assert set(result.possible_root_causes[0].evidence_ids) == {1, 2}


def test_later_success_does_not_report_previous_failure_as_current() -> None:
    result = analyze([record(5, "tcp", "success"), record(4, "tcp", "timeout", minutes=2)], NOW)
    assert result.conflicting_evidence
    assert not result.possible_root_causes
    assert {fact.run_id for fact in result.evidence} == {4, 5}


def test_no_fresh_evidence() -> None:
    for runs in (
        [],
        [record(5, "tcp", "timeout", minutes=16)],
        [record(5, "ssh", "auth_error", minutes=-1)],
        [record(5, "icmp", "parse_error")],
    ):
        result = analyze(runs, NOW)
        assert result.severity == "unknown" and result.missing_information
        assert not result.possible_root_causes and not result.evidence


def test_loss_and_latency_with_untrusted_metrics() -> None:
    result = analyze(
        [record(2, "icmp", "partial_loss", packet_loss_percent=25, avg_rtt_ms=142)], NOW
    )
    assert len(result.possible_root_causes) == 2
    assert "25%" in result.evidence[0].observation
    assert "142 ms" in result.evidence[0].observation
    invalid = record(1, "icmp", "success", packet_loss_percent=True, avg_rtt_ms="sensitive")
    assert not analyze([invalid], NOW).possible_root_causes
    inconsistent = record(3, "icmp", "success", packet_loss_percent=100)
    assert analyze([inconsistent], NOW).conflicting_evidence


def test_route_on_down_interface() -> None:
    link = record(
        12,
        "ssh",
        "success",
        command="interfaces",
        parse_status="parsed",
        truncated=False,
        interfaces=[{"name": "Ethernet0", "oper_status": "down"}],
    )
    route = record(
        11,
        "ssh",
        "success",
        command="routing_table",
        parse_status="parsed",
        truncated=False,
        routes=[{"interface": "Ethernet0", "destination": "192.0.2.0/24"}],
    )
    result = analyze([link, route], NOW)
    assert len(result.possible_root_causes) == 2
    assert "egress" in result.possible_root_causes[1].cause
    assert result.possible_root_causes[1].evidence_ids == [11, 12]
    assert "Ethernet0" not in result.model_dump_json()


def test_default_route_change_needs_two_complete_snapshots() -> None:
    previous = record(
        1,
        "ssh",
        "success",
        minutes=2,
        command="routing_table",
        parse_status="parsed",
        truncated=False,
        routes=[{"destination": "0.0.0.0/0", "interface": "eth0"}],
    )
    current = record(
        2,
        "ssh",
        "success",
        command="routing_table",
        parse_status="parsed",
        truncated=False,
        routes=[{"destination": "192.0.2.0/24", "interface": "eth1"}],
    )
    assert not analyze([current], NOW).possible_root_causes
    result = analyze([current, previous], NOW)
    assert "default route" in result.summary
    assert result.possible_root_causes[0].evidence_ids == [1, 2]
    for change in ({"parse_status": "partial"}, {"truncated": True}, {"routes": [{}]}):
        incomplete = current.model_copy(update={"result": current.result | change})
        assert not analyze([incomplete, previous], NOW).possible_root_causes


def test_legacy_ssh_success_has_no_implicit_state() -> None:
    old = record(1, "ssh", "success", command="routing_table", exit_status=0, truncated=False)
    result = analyze([old], NOW)
    assert result.missing_information and not result.possible_root_causes
    assert "legacy" in result.missing_information[0]
