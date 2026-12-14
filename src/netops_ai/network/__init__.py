"""Network connectivity and DNS resolution utilities."""

from __future__ import annotations

from netops_ai.network.connectivity import check_tcp, resolve_dns
from netops_ai.network.models import (
    ConnectionStatus,
    DnsResolutionResult,
    TcpCheckResult,
)

__all__ = [
    "ConnectionStatus",
    "DnsResolutionResult",
    "TcpCheckResult",
    "check_tcp",
    "resolve_dns",
]
