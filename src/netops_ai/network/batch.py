"""Concurrent execution helpers for I/O-bound network diagnostics."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from netops_ai.network.connectivity import check_tcp
from netops_ai.network.icmp import check_ping
from netops_ai.network.models import (
    PingCheckRequest,
    PingResult,
    TcpCheckRequest,
    TcpCheckResult,
)

MIN_BATCH_WORKERS = 1
MAX_BATCH_WORKERS = 64

_TRequest = TypeVar("_TRequest")
_TResult = TypeVar("_TResult")


def _validate_max_workers(max_workers: int) -> int:
    """Validate max_workers is an integer within allowed bounds."""
    if (
        isinstance(max_workers, bool)
        or not isinstance(max_workers, int)
        or not (MIN_BATCH_WORKERS <= max_workers <= MAX_BATCH_WORKERS)
    ):
        raise ValueError(
            f"max_workers must be an integer between {MIN_BATCH_WORKERS} and {MAX_BATCH_WORKERS}"
        )
    return max_workers


def _run_batch(
    requests: Sequence[_TRequest],
    worker: Callable[[_TRequest], _TResult],
    max_workers: int,
) -> list[_TResult]:
    """Execute a sequence of requests concurrently while preserving input order."""
    validated_workers = _validate_max_workers(max_workers)
    if not requests:
        return []

    worker_count = min(validated_workers, len(requests))
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        return list(executor.map(worker, requests))


def _execute_tcp_request(request: TcpCheckRequest) -> TcpCheckResult:
    """Run a single TcpCheckRequest."""
    return check_tcp(request.host, request.port, timeout=request.timeout)


def _execute_ping_request(request: PingCheckRequest) -> PingResult:
    """Run a single PingCheckRequest."""
    return check_ping(request.host, count=request.count, timeout=request.timeout)


def run_tcp_checks(
    requests: Sequence[TcpCheckRequest],
    max_workers: int = 10,
) -> list[TcpCheckResult]:
    """Run TCP connectivity checks concurrently and return results in input order."""
    return _run_batch(requests, _execute_tcp_request, max_workers=max_workers)


def run_ping_checks(
    requests: Sequence[PingCheckRequest],
    max_workers: int = 10,
) -> list[PingResult]:
    """Run ICMP ping checks concurrently and return results in input order."""
    return _run_batch(requests, _execute_ping_request, max_workers=max_workers)
