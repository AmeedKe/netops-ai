"""Data models for network connectivity and DNS resolution checks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ConnectionStatus(StrEnum):
    """Outcome status for network connectivity and DNS checks."""

    SUCCESS = "success"
    CONNECTION_REFUSED = "connection_refused"
    TIMEOUT = "timeout"
    DNS_ERROR = "dns_error"
    NETWORK_ERROR = "network_error"


@dataclass(frozen=True, slots=True)
class TcpCheckResult:
    """Structured result of a single TCP connectivity check."""

    host: str
    port: int
    status: ConnectionStatus
    connection_time_ms: float
    error: str | None = None


@dataclass(frozen=True, slots=True)
class DnsResolutionResult:
    """Structured result of a DNS resolution lookup."""

    host: str
    ipv4_addresses: tuple[str, ...]
    ipv6_addresses: tuple[str, ...]
    status: ConnectionStatus
    error: str | None = None
