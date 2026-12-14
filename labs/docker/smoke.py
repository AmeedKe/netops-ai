"""Manual live checks for the running Docker lab. Run from the host."""

from __future__ import annotations

import argparse
import subprocess
from ipaddress import IPv4Address
from pathlib import Path

from netops_ai.config import ConfigurationError, load_ssh_settings, resolve_credentials
from netops_ai.network import (
    ALLOWED_DIAGNOSTIC_COMMANDS,
    ConnectionStatus,
    PingStatus,
    SshStatus,
    check_ping,
    check_tcp,
    load_inventory,
    resolve_dns,
    run_device_diagnostic,
)

LAB = Path(__file__).resolve().parent


def check_bridge(source: str, peer: str) -> bool:
    """Resolve the peer's service name and ping it from inside the Docker network."""
    compose = ["docker", "compose", "exec", "-T", "--user", "netops", source]
    ping = ["ping", "-4", "-c", "2", "-W", "2", peer]
    try:
        result = subprocess.run(
            compose + ping,
            cwd=LAB,
            timeout=15,
            stdout=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ping", type=IPv4Address, help="Optional host-reachable lab IPv4")
    args = parser.parse_args()
    inventory = load_inventory(LAB / "inventory.example.json")
    settings = load_ssh_settings()

    dns = resolve_dns("localhost")
    print(f"Host resolution localhost: {dns.status}")
    passed = dns.status == ConnectionStatus.SUCCESS and "127.0.0.1" in dns.ipv4_addresses
    if args.ping:
        ping = check_ping(str(args.ping), count=2)
        print(f"Host ICMP to {args.ping}: {ping.status}")
        passed &= ping.status == PingStatus.SUCCESS

    for device in inventory.values():
        tcp = check_tcp(device.host, device.port, timeout=3)
        print(f"{device.device_id} TCP {device.host}:{device.port}: {tcp.status}")
        if tcp.status != ConnectionStatus.SUCCESS:
            passed = False
            continue

        credentials = resolve_credentials(device.credential_ref, device.username)
        for command in ALLOWED_DIAGNOSTIC_COMMANDS[device.platform]:
            result = run_device_diagnostic(device, command, settings, credentials)
            status = "truncated" if result.truncated else result.status
            print(f"{device.device_id} SSH {command.value}: {status}")
            passed &= result.status == SshStatus.SUCCESS and not result.truncated

    for source, peer in (("node1", "node2"), ("node2", "node1")):
        reachable = check_bridge(source, peer)
        print(f"{source} -> {peer} Docker DNS + ICMP: {'success' if reachable else 'failed'}")
        passed &= reachable

    return 0 if passed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ConfigurationError as exc:
        raise SystemExit(str(exc)) from None
