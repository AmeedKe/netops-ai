"""One bounded diagnostic. Emit only approved metrics, never raw remote output."""

import json
import os
import sys
from typing import Any

from netops_ai.backend.schemas import DiagnosticRequest
from netops_ai.config import ConfigurationError, load_ssh_settings, resolve_credentials
from netops_ai.network import (
    DevicePlatform,
    DeviceTarget,
    SshStatus,
    check_ping,
    check_tcp,
    resolve_dns,
    run_device_diagnostic,
)
from netops_ai.network.ssh_parsing import parse_ssh


def diagnose(target: DeviceTarget, request: DiagnosticRequest) -> tuple[str, dict[str, Any]]:
    if request.diagnostic_type == "tcp":
        tcp = check_tcp(target.host, target.port)
        return tcp.status.value, {"connection_time_ms": tcp.connection_time_ms}
    if request.diagnostic_type == "dns":
        dns = resolve_dns(target.host)
        return dns.status.value, {
            "ipv4_addresses": list(dns.ipv4_addresses),
            "ipv6_addresses": list(dns.ipv6_addresses),
        }
    if request.diagnostic_type == "icmp":
        ping = check_ping(target.host)
        return ping.status.value, {
            "packets_sent": ping.packets_sent,
            "packets_received": ping.packets_received,
            "packet_loss_percent": ping.packet_loss_percent,
            "min_rtt_ms": ping.min_rtt_ms,
            "avg_rtt_ms": ping.avg_rtt_ms,
            "max_rtt_ms": ping.max_rtt_ms,
        }

    if request.command is None:
        raise ValueError("Missing SSH command.")
    try:
        settings = load_ssh_settings()
        credentials = resolve_credentials(target.credential_ref, target.username)
    except ConfigurationError:
        return "configuration_error", {}
    ssh = run_device_diagnostic(target, request.command, settings, credentials)
    metrics: dict[str, Any] = {"exit_status": ssh.exit_status, "truncated": ssh.truncated}
    if ssh.status == SshStatus.SUCCESS:
        parsed = parse_ssh(target.platform, request.command, ssh.stdout, truncated=ssh.truncated)
        # Keep the legacy metadata-only representation when no fields are recognized.
        if parsed["parse_status"] != "unrecognized":
            metrics.update(parsed)
    return ssh.status.value, metrics


if __name__ == "__main__":
    if os.name == "nt":
        from netops_ai.backend.windows_job import join_diagnostic_job

        join_diagnostic_job()
    device, payload = json.load(sys.stdin.buffer)
    device["platform"] = DevicePlatform(device["platform"])
    outcome = diagnose(DeviceTarget(**device), DiagnosticRequest.model_validate(payload))
    print(json.dumps(outcome, allow_nan=False))
