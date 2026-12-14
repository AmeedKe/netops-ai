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


class PingStatus(StrEnum):
    """Outcome status for ICMP ping diagnostics."""

    SUCCESS = "success"
    PARTIAL_LOSS = "partial_loss"
    NO_REPLY = "no_reply"
    TIMEOUT = "timeout"
    COMMAND_ERROR = "command_error"
    PARSE_ERROR = "parse_error"


@dataclass(frozen=True, slots=True)
class PingResult:
    """Structured result of an ICMP ping check."""

    host: str
    status: PingStatus
    packets_sent: int | None = None
    packets_received: int | None = None
    packet_loss_percent: float | None = None
    min_rtt_ms: float | None = None
    avg_rtt_ms: float | None = None
    max_rtt_ms: float | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class TcpCheckRequest:
    """Input specification for a batch TCP connectivity check."""

    host: str
    port: int
    timeout: float = 5.0


@dataclass(frozen=True, slots=True)
class PingCheckRequest:
    """Input specification for a batch ICMP ping check."""

    host: str
    count: int = 4
    timeout: float = 2.0
