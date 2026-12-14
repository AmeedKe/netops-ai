"""Network connectivity, ICMP diagnostics, and concurrent batch utilities."""

from __future__ import annotations

from netops_ai.network.batch import run_ping_checks, run_tcp_checks
from netops_ai.network.connectivity import check_tcp, resolve_dns
from netops_ai.network.icmp import check_ping
from netops_ai.network.models import (
    ConnectionStatus,
    DnsResolutionResult,
    PingCheckRequest,
    PingResult,
    PingStatus,
    TcpCheckRequest,
    TcpCheckResult,
)

__all__ = [
    "ConnectionStatus",
    "DnsResolutionResult",
    "PingCheckRequest",
    "PingResult",
    "PingStatus",
    "TcpCheckRequest",
    "TcpCheckResult",
    "check_ping",
    "check_tcp",
    "resolve_dns",
    "run_ping_checks",
    "run_tcp_checks",
]
