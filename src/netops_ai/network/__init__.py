"""Network connectivity, ICMP diagnostics, and concurrent batch utilities."""

from __future__ import annotations

from netops_ai.network.batch import run_ping_checks, run_tcp_checks
from netops_ai.network.connectivity import check_tcp, resolve_dns
from netops_ai.network.icmp import check_ping
from netops_ai.network.inventory import DeviceTarget, InventoryError, load_inventory
from netops_ai.network.models import (
    ConnectionStatus,
    DnsResolutionResult,
    PingCheckRequest,
    PingResult,
    PingStatus,
    TcpCheckRequest,
    TcpCheckResult,
)
from netops_ai.network.ssh_client import (
    ALLOWED_DIAGNOSTIC_COMMANDS,
    ParamikoSshClient,
    SshClient,
    run_device_diagnostic,
)
from netops_ai.network.ssh_models import (
    DevicePlatform,
    DiagnosticCommand,
    SshCommandResult,
    SshConnectionConfig,
    SshCredentials,
    SshStatus,
)

__all__ = [
    "ALLOWED_DIAGNOSTIC_COMMANDS",
    "ConnectionStatus",
    "DevicePlatform",
    "DeviceTarget",
    "DiagnosticCommand",
    "DnsResolutionResult",
    "InventoryError",
    "ParamikoSshClient",
    "PingCheckRequest",
    "PingResult",
    "PingStatus",
    "SshClient",
    "SshCommandResult",
    "SshConnectionConfig",
    "SshCredentials",
    "SshStatus",
    "TcpCheckRequest",
    "TcpCheckResult",
    "check_ping",
    "check_tcp",
    "load_inventory",
    "resolve_dns",
    "run_device_diagnostic",
    "run_ping_checks",
    "run_tcp_checks",
]
