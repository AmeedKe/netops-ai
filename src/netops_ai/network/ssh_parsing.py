"""Extract only bounded, typed fields from the existing read-only SSH commands."""

import re
from ipaddress import IPv4Address, IPv4Network, ip_interface
from typing import Any

from netops_ai.network.ssh_models import DevicePlatform, DiagnosticCommand

_MAX_CHARS = 32_768
_MAX_ROWS = 64
_MAX_LINE = 512
_NAME = re.compile(
    r"(?:lo|Bridge|(?:eth|Ethernet|PortChannel|Vlan|Loopback|bond|tun|tap|mgmt|docker)"
    r"[0-9]{1,6}(?:\.[0-9]{1,4})?|(?:en|wl)[opsx][a-z0-9]{1,16}|(?:br-|veth)[a-f0-9]{1,16})"
)
_STATES = {"UP", "DOWN", "UNKNOWN", "LOWERLAYERDOWN", "DORMANT", "NOTPRESENT", "TESTING"}
_UPTIME = re.compile(
    r"^\s*\d{1,2}:\d{2}(?::\d{2})?\s+up\s+"
    r"(?:(\d{1,6}) days?,\s+)?(?:(\d{1,2}):(\d{2})|(\d{1,4}) min),"
)


def _interface(line: str, link: bool) -> dict[str, Any]:
    name, state, *values = line.split()
    name = name.partition("@")[0]
    if not _NAME.fullmatch(name) or state not in _STATES:
        raise ValueError
    row: dict[str, Any] = {"name": name, "oper_status": state.lower(), "admin_status": "unknown"}
    if link:
        # ip -br link includes explicit administrative flags. Ignore MAC addresses.
        flags = re.search(r"<([A-Z0-9_,\-]+)>\s*$", line)
        if flags:
            row["admin_status"] = "up" if "UP" in flags[1].split(",") else "down"
    else:
        addresses = [value for value in values if value != "<peer>"]
        if len(addresses) > 8 or any("/" not in v or "%" in v for v in addresses):
            raise ValueError
        row["addresses"] = [str(ip_interface(value)) for value in addresses]
    return row


def _route(line: str) -> dict[str, Any]:
    destination, *tokens = line.split()
    network = IPv4Network("0.0.0.0/0" if destination == "default" else destination)
    device = tokens[tokens.index("dev") + 1]
    if not _NAME.fullmatch(device) or "nexthop" in tokens:
        raise ValueError
    row: dict[str, Any] = {
        "destination": str(network),
        "interface": device,
        "link_down": "linkdown" in tokens,
    }
    if "via" in tokens:
        row["gateway"] = str(IPv4Address(tokens[tokens.index("via") + 1]))
    return row


def _system(platform: DevicePlatform, lines: list[str]) -> dict[str, str]:
    if platform == DevicePlatform.LINUX:
        # Exclude nodename and the remainder of uname -a.
        match = re.match(r"Linux\s+\S+\s+([0-9]{1,5}(?:\.[0-9]{1,5}){1,4})(?:[-+\s]|$)", lines[0])
        return {"kernel_version": match[1]} if match else {}

    result = {}
    for line in lines:
        key, _, value = line.partition(":")
        value = value.strip().strip("'\"")
        if key == "build_version" and re.fullmatch(r"\d{6}(?:[.-]\d{1,10}){0,3}", value):
            result["build_version"] = value
        if key == "commit_id" and re.fullmatch("[a-fA-F0-9]{7,40}", value):
            result["commit_id"] = value[:12]
    return result


def parse_ssh(
    platform: DevicePlatform, command: DiagnosticCommand, stdout: str, *, truncated: bool = False
) -> dict[str, Any]:
    """An incomplete or unrecognized snapshot cannot establish that a route is absent."""
    if platform not in (DevicePlatform.LINUX, DevicePlatform.SONIC):
        return {"parse_status": "unsupported"}
    if truncated or len(stdout) > _MAX_CHARS:
        return {"parse_status": "truncated"}
    lines = [line for line in stdout.splitlines() if line.strip()]
    if not lines:
        return {"parse_status": "unrecognized"}
    if len(lines) > _MAX_ROWS or any(len(line) > _MAX_LINE for line in lines):
        return {"parse_status": "truncated"}

    data: dict[str, Any] = {}
    if command == DiagnosticCommand.SYSTEM_INFO:
        data = _system(platform, lines)
    elif command == DiagnosticCommand.UPTIME:
        match = _UPTIME.match(lines[0])
        if match:
            days, hours, minutes, short = map(int, match.groups("0"))
            if minutes < 60 and hours < 24:
                data["uptime_minutes"] = (days * 24 + hours) * 60 + minutes + short
    elif command in (
        DiagnosticCommand.INTERFACES,
        DiagnosticCommand.INTERFACE_ADDRESSES,
        DiagnosticCommand.ROUTING_TABLE,
    ):
        routing = command == DiagnosticCommand.ROUTING_TABLE
        link = platform == DevicePlatform.SONIC and command == DiagnosticCommand.INTERFACES
        rows = []
        for line in lines:
            try:
                rows.append(_route(line) if routing else _interface(line, link))
            except (ValueError, IndexError):
                continue
        if rows:
            return {
                "parse_status": "parsed" if len(rows) == len(lines) else "partial",
                "routes" if routing else "interfaces": rows,
            }
    return {"parse_status": "parsed", **data} if data else {"parse_status": "unrecognized"}
