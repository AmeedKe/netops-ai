"""Deterministic unit tests for concurrent batch network checks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import patch

import pytest

from netops_ai.network import (
    ConnectionStatus,
    PingCheckRequest,
    PingResult,
    PingStatus,
    TcpCheckRequest,
    TcpCheckResult,
    run_ping_checks,
    run_tcp_checks,
)


def test_run_tcp_checks_empty_input() -> None:
    """Verify empty TCP request batch returns [] without creating a thread pool."""
    with patch("netops_ai.network.batch.ThreadPoolExecutor") as mock_pool:
        assert run_tcp_checks([]) == []
    mock_pool.assert_not_called()


def test_run_ping_checks_empty_input() -> None:
    """Verify empty ping request batch returns [] without creating a thread pool."""
    with patch("netops_ai.network.batch.ThreadPoolExecutor") as mock_pool:
        assert run_ping_checks([]) == []
    mock_pool.assert_not_called()


@pytest.mark.parametrize("bad_workers", [0, -1, 65, True, "4"])
def test_batch_invalid_max_workers_raises_value_error(bad_workers: Any) -> None:
    """Verify invalid max_workers raises ValueError even when requests are empty."""
    with pytest.raises(ValueError):
        run_tcp_checks([], max_workers=bad_workers)
    with pytest.raises(ValueError):
        run_ping_checks([], max_workers=bad_workers)


def test_run_tcp_checks_mixed_outcomes_and_order_preservation() -> None:
    """Verify concurrent TCP checks preserve input order across mixed outcomes."""
    requests = [
        TcpCheckRequest(host="127.0.0.1", port=22, timeout=1.0),
        TcpCheckRequest(host="192.0.2.1", port=443, timeout=2.0),
        TcpCheckRequest(host="192.0.2.2", port=80, timeout=1.5),
    ]
    fake_results = {
        ("127.0.0.1", 22): TcpCheckResult("127.0.0.1", 22, ConnectionStatus.SUCCESS, 1.2),
        ("192.0.2.1", 443): TcpCheckResult(
            "192.0.2.1", 443, ConnectionStatus.TIMEOUT, 2000.0, "timed out"
        ),
        ("192.0.2.2", 80): TcpCheckResult(
            "192.0.2.2", 80, ConnectionStatus.CONNECTION_REFUSED, 2.5, "refused"
        ),
    }

    def fake_check_tcp(host: str, port: int, timeout: float = 5.0) -> TcpCheckResult:
        return fake_results[(host, port)]

    with patch("netops_ai.network.batch.check_tcp", side_effect=fake_check_tcp):
        results = run_tcp_checks(requests, max_workers=2)

    assert results == [
        fake_results[("127.0.0.1", 22)],
        fake_results[("192.0.2.1", 443)],
        fake_results[("192.0.2.2", 80)],
    ]


def test_run_ping_checks_mixed_outcomes_and_order_preservation() -> None:
    """Verify concurrent ping checks preserve input order across mixed outcomes."""
    requests = [
        PingCheckRequest(host="127.0.0.1", count=2, timeout=1.0),
        PingCheckRequest(host="192.0.2.10", count=4, timeout=1.0),
        PingCheckRequest(host="192.0.2.20", count=4, timeout=1.0),
    ]
    fake_results = {
        "127.0.0.1": PingResult("127.0.0.1", PingStatus.SUCCESS, 2, 2, 0.0, 0.1, 0.2, 0.3),
        "192.0.2.10": PingResult("192.0.2.10", PingStatus.PARTIAL_LOSS, 4, 2, 50.0, 5.0, 6.0, 7.0),
        "192.0.2.20": PingResult("192.0.2.20", PingStatus.NO_REPLY, 4, 0, 100.0),
    }

    def fake_check_ping(host: str, count: int = 4, timeout: float = 2.0) -> PingResult:
        return fake_results[host]

    with patch("netops_ai.network.batch.check_ping", side_effect=fake_check_ping):
        results = run_ping_checks(requests, max_workers=3)

    assert results == [
        fake_results["127.0.0.1"],
        fake_results["192.0.2.10"],
        fake_results["192.0.2.20"],
    ]


@pytest.mark.parametrize(
    ("num_requests", "requested_workers", "expected_workers"),
    [
        (2, 10, 2),
        (5, 2, 2),
    ],
)
def test_batch_clamps_worker_count(
    num_requests: int,
    requested_workers: int,
    expected_workers: int,
) -> None:
    """Verify ThreadPoolExecutor receives min(max_workers, len(requests))."""
    requests = [TcpCheckRequest(host="127.0.0.1", port=8000 + i) for i in range(num_requests)]

    with (
        patch(
            "netops_ai.network.batch.ThreadPoolExecutor",
            wraps=ThreadPoolExecutor,
        ) as mock_pool,
        patch(
            "netops_ai.network.batch.check_tcp",
            side_effect=lambda host, port, timeout=5.0: TcpCheckResult(
                host, port, ConnectionStatus.SUCCESS, 1.0
            ),
        ),
    ):
        results = run_tcp_checks(requests, max_workers=requested_workers)

    assert len(results) == num_requests
    mock_pool.assert_called_once_with(max_workers=expected_workers)


def test_batch_propagates_unexpected_programming_errors() -> None:
    """Verify unexpected exceptions from workers are not silently suppressed."""
    requests = [TcpCheckRequest(host="127.0.0.1", port=22)]

    with (
        patch("netops_ai.network.batch.check_tcp", side_effect=RuntimeError("unexpected bug")),
        pytest.raises(RuntimeError, match="unexpected bug"),
    ):
        run_tcp_checks(requests, max_workers=1)
