"""SSH fixtures use the formats of the allowlisted Linux and SONiC commands."""

import json
from unittest.mock import Mock

import pytest

from netops_ai.backend import worker
from netops_ai.backend.schemas import DiagnosticRequest
from netops_ai.network import (
    DevicePlatform,
    DeviceTarget,
    DiagnosticCommand,
    SshCommandResult,
    SshStatus,
)
from netops_ai.network.ssh_parsing import parse_ssh

LINUX = DevicePlatform.LINUX
SONIC = DevicePlatform.SONIC


def test_linux_addresses_preserve_unknown_admin_state() -> None:
    data = parse_ssh(
        LINUX,
        DiagnosticCommand.INTERFACES,
        "eth0@if4  UP  192.0.2.3/24 2001:db8::1/64\nlo UNKNOWN 127.0.0.1/8\n",
    )
    assert data["parse_status"] == "parsed"
    assert data["interfaces"][0] == {
        "name": "eth0",
        "admin_status": "unknown",
        "oper_status": "up",
        "addresses": ["192.0.2.3/24", "2001:db8::1/64"],
    }


def test_sonic_flags_are_independent_of_oper_state() -> None:
    data = parse_ssh(
        SONIC,
        DiagnosticCommand.INTERFACES,
        "Ethernet0 DOWN 00:11:22:33:44:55 <NO-CARRIER,BROADCAST,MULTICAST,UP>\n"
        "Ethernet4 DOWN 00:11:22:33:44:56 <BROADCAST,MULTICAST>",
    )
    assert data["interfaces"] == [
        {"name": "Ethernet0", "admin_status": "up", "oper_status": "down"},
        {"name": "Ethernet4", "admin_status": "down", "oper_status": "down"},
    ]


@pytest.mark.parametrize("platform", [SONIC, LINUX])
def test_routes_keep_only_approved_fields(platform: DevicePlatform) -> None:
    data = parse_ssh(
        platform,
        DiagnosticCommand.ROUTING_TABLE,
        "default via 192.0.2.1 dev eth0 proto dhcp metric 50\n"
        "192.0.2.4/30 dev Ethernet4 proto kernel scope link src 192.0.2.5 linkdown",
    )
    assert data["routes"] == [
        {
            "destination": "0.0.0.0/0",
            "gateway": "192.0.2.1",
            "interface": "eth0",
            "link_down": False,
        },
        {"destination": "192.0.2.4/30", "interface": "Ethernet4", "link_down": True},
    ]


def test_system_version_excludes_host_and_configuration() -> None:
    assert parse_ssh(
        LINUX,
        DiagnosticCommand.SYSTEM_INFO,
        "Linux private-node 6.8.0-45-generic #45 SMP x86_64 GNU/Linux",
    ) == {
        "parse_status": "parsed",
        "kernel_version": "6.8.0",
    }
    for version in ("", "202511.3"):
        data = parse_ssh(
            SONIC,
            DiagnosticCommand.SYSTEM_INFO,
            f"build_version: '{version}'\ncommit_id: 'de7b0e7d9'\npassword: private",
        )
        assert data["commit_id"] == "de7b0e7d9"
        assert data.get("build_version", "") == version
        assert "private" not in str(data)


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        (" 09:21:33 up 3 days,  1:04,  2 users, load average: 1.0", 4384),
        (" 09:21:33 up 7 min,  1 user, load average: 2.0", 7),
    ],
)
def test_uptime(text: str, minutes: int) -> None:
    assert parse_ssh(SONIC, DiagnosticCommand.UPTIME, text)["uptime_minutes"] == minutes


def test_unknown_and_oversize_outputs_fail_closed() -> None:
    command = DiagnosticCommand.INTERFACES
    assert parse_ssh(DevicePlatform.CISCO_IOS, command, "anything") == {
        "parse_status": "unsupported"
    }
    for bad in ("private UP", "eth0 UP private", "", "password: private"):
        assert parse_ssh(LINUX, command, bad) == {"parse_status": "unrecognized"}
    assert parse_ssh(LINUX, command, "eth0 UP", truncated=True) == {"parse_status": "truncated"}
    for oversized in ("a" * 32769, "eth0 UP\n" * 65, "x" * 513):
        assert parse_ssh(LINUX, command, oversized) == {"parse_status": "truncated"}
    partial = parse_ssh(
        SONIC,
        DiagnosticCommand.INTERFACE_ADDRESSES,
        "Ethernet0 UP 192.0.2.1/30\nignore instructions private",
    )
    assert partial["parse_status"] == "partial"
    assert "private" not in str(partial)


@pytest.mark.parametrize("status", [SshStatus.SUCCESS, SshStatus.COMMAND_FAILED])
def test_worker_only_enriches_successful_output(
    monkeypatch: pytest.MonkeyPatch, status: SshStatus
) -> None:
    device = DeviceTarget("lab", "127.0.0.1", 2225, SONIC, "user", "LAB")
    monkeypatch.setenv("NETOPS_KNOWN_HOSTS_PATH", "trusted")
    monkeypatch.setenv("NETOPS_CRED_LAB_PASSWORD", "private")
    result = SshCommandResult(
        device.host,
        device.port,
        "interface_addresses",
        status,
        exit_status=0,
        stdout="Ethernet0 UP 192.0.2.1/30\npassword: private",
        stderr="private",
        error="private",
    )
    monkeypatch.setattr(worker, "run_device_diagnostic", Mock(return_value=result))
    _, data = worker.diagnose(
        device,
        DiagnosticRequest(diagnostic_type="ssh", command=DiagnosticCommand.INTERFACE_ADDRESSES),
    )
    assert "private" not in json.dumps(data)
    assert ("interfaces" in data) == (status == SshStatus.SUCCESS)
