"""Live SSH checks for the pinned SONiC VS lab. No command output is logged."""

from __future__ import annotations

import re
from pathlib import Path

from netops_ai.config import ConfigurationError, load_ssh_settings, resolve_credentials
from netops_ai.network import (
    DevicePlatform,
    DiagnosticCommand,
    SshStatus,
    load_inventory,
    run_device_diagnostic,
)

EXPECTED = {
    DiagnosticCommand.SYSTEM_INFO: (r"commit_id: 'de7b0e7d9'", r"asic_type: vs"),
    # TAP devices can report UNKNOWN operstate even when both link flags are set.
    DiagnosticCommand.INTERFACES: (
        r"^Ethernet0\s+.*<[^>]*\bUP,LOWER_UP\b",
        r"^Ethernet4\s+.*<[^>]*\bUP,LOWER_UP\b",
    ),
    DiagnosticCommand.INTERFACE_ADDRESSES: (
        r"^Ethernet0\s+\S+\s+192\.0\.2\.1/30\b",
        r"^Ethernet4\s+\S+\s+192\.0\.2\.5/30\b",
    ),
    DiagnosticCommand.ROUTING_TABLE: (
        r"^192\.0\.2\.0/30 dev Ethernet0\b",
        r"^192\.0\.2\.4/30 dev Ethernet4\b",
    ),
    DiagnosticCommand.UPTIME: (r"\bup\s+\d",),
}


def main() -> int:
    device = load_inventory(Path(__file__).with_name("inventory.example.json"))["sw1"]
    if device.platform is not DevicePlatform.SONIC:
        raise ConfigurationError("Expected a SONiC switch")
    settings = load_ssh_settings()
    credentials = resolve_credentials(device.credential_ref, device.username)
    passed = 0
    for command, patterns in EXPECTED.items():
        result = run_device_diagnostic(device, command, settings, credentials)
        if result.status != SshStatus.SUCCESS:
            print(f"{command.value}: {result.status}")
        elif result.truncated or not all(re.search(p, result.stdout, re.M) for p in patterns):
            print(f"{command.value}: incomplete or unexpected output")
        else:
            print(f"{command.value}: success")
            passed += 1
    print(f"SONiC live SSH checks passed {passed}/{len(EXPECTED)}")
    return int(passed != len(EXPECTED))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ConfigurationError as exc:
        raise SystemExit(str(exc)) from None
