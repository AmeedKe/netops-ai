"""Opt-in, passive, loopback-only observation of local OS tables."""

import json
import subprocess
import sys
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from shutil import which

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool

from netops_ai.backend.demo import LOCAL_ORIGINS
from netops_ai.backend.repository import Repository
from netops_ai.network import DevicePlatform, DeviceTarget, InventoryError

_PRIVATE = tuple(IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_WINDOWS = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
@{
 interfaces=@(Get-NetIPAddress -AddressFamily IPv4 | Select-Object -First 64 |
  ForEach-Object { @{dev=$_.InterfaceAlias; cidr="$($_.IPAddress)/$($_.PrefixLength)"} })
 routes=@(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Select-Object -First 64 |
  ForEach-Object { @{dev=$_.InterfaceAlias; gateway=$_.NextHop} })
 neighbors=@(Get-NetNeighbor -AddressFamily IPv4 | Where-Object {
  $_.State -in 'Reachable','Stale','Delay','Probe','Permanent'
 } | Select-Object -First 256 | ForEach-Object {
  @{dev=$_.InterfaceAlias; dst=$_.IPAddress; lladdr=$_.LinkLayerAddress}
 })
} | ConvertTo-Json -Compress -Depth 4
"""


def _read(*argv: str):
    output = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=8,
        check=True,
    ).stdout
    if len(output) > 512_000:
        raise ValueError
    return json.loads(output)


def tables() -> dict:
    if sys.platform == "win32":
        return _read("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS)
    if sys.platform == "linux" and (ip := which("ip")):
        return {
            "interfaces": [
                {"dev": iface["ifname"], "cidr": str(a["local"]) + "/" + str(a["prefixlen"])}
                for iface in _read(ip, "-j", "-4", "address", "show")
                for a in iface["addr_info"]
            ],
            "routes": _read(ip, "-j", "-4", "route", "show", "default"),
            "neighbors": _read(ip, "-j", "-4", "neigh", "show"),
        }
    raise OSError


def observe() -> dict:
    try:
        data = tables()
        interfaces = []
        networks = []
        own = set()
        for row in data["interfaces"][:64]:
            iface = IPv4Interface(row["cidr"])
            if iface.ip.is_loopback:
                continue
            name = row["dev"]
            gateway = next((r.get("gateway") for r in data["routes"] if r.get("dev") == name), None)
            interfaces.append(
                {
                    "name": name,
                    "address": str(iface),
                    "network": str(iface.network),
                    "gateway": gateway,
                }
            )
            own.add(iface.ip)
            networks.append((name, iface.network))
        neighbors = []
        for row in data["neighbors"][:256]:
            address = IPv4Address(row["dst"])
            mac = row.get("lladdr")
            if (
                address in own
                or not mac
                or not any(address in n for n in _PRIVATE)
                or not any(
                    dev == row["dev"]
                    and address in net
                    and address not in {net.network_address, net.broadcast_address}
                    for dev, net in networks
                )
            ):
                continue
            neighbors.append({"name": row["dev"], "address": str(address), "mac": mac})
        return {"interfaces": interfaces, "neighbors": neighbors}
    except (KeyError, TypeError, OSError, ValueError, subprocess.SubprocessError):
        raise HTTPException(503, "Local network tables unavailable.") from None


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: IPv4Address
    approved: StrictBool
    platform: DevicePlatform


def _local(request: Request) -> None:
    if (
        not request.client
        or request.client.host not in {"127.0.0.1", "::1"}
        or request.url.hostname not in {"localhost", "127.0.0.1"}
        or request.headers.get("x-netopsai") != "dashboard"
        or (request.headers.get("origin") or request.method != "GET")
        and request.headers.get("origin") not in LOCAL_ORIGINS
    ):
        raise HTTPException(403)


def discovery_routes(repository: Repository) -> APIRouter:
    router = APIRouter(prefix="/discovery", dependencies=[Depends(_local)])

    @router.get("")
    def read() -> dict:
        return observe()

    @router.post("/import")
    def approve(body: Approval) -> dict:
        ip = str(body.address)
        if not body.approved or not any(n["address"] == ip for n in observe()["neighbors"]):
            raise HTTPException(403)
        name = "lan-" + ip.replace(".", "-")
        target = DeviceTarget(name, ip, 22, body.platform, "netops", name)
        try:
            return {"added": repository.import_devices({name: target}), "device_id": name}
        except InventoryError:
            raise HTTPException(409, "Inventory conflict.") from None

    return router
