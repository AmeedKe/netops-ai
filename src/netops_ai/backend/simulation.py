"""Small routed IPv4 model. Addresses are values only, never socket destinations."""

from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from netops_ai.backend.schemas import DiagnosticRequest
from netops_ai.network import DevicePlatform, DiagnosticCommand

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,23}$")]
Port = Annotated[int, Field(strict=True, ge=0, le=3)]
Scenario = Literal["healthy", "link", "route", "subnet", "dns", "refused", "auth", "loss", "empty"]


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)


class Interface(Config):
    address: IPv4Interface | None = None
    enabled: StrictBool = True


class Route(Config):
    destination: IPv4Network
    via: IPv4Address


class Node(Config):
    id: Name
    platform: DevicePlatform
    x: int = Field(ge=-2000, le=2000)
    y: int = Field(ge=-2000, le=2000)
    interfaces: list[Interface] = Field(min_length=1, max_length=4)
    gateway: IPv4Address | None = None
    routes: list[Route] = Field(default_factory=list, max_length=6)
    dns: StrictBool = True
    listener: StrictBool = True
    auth: StrictBool = True
    loss: int = Field(default=0, ge=0, le=100)
    latency: int = Field(default=2, ge=1, le=2000)

    @property
    def ip(self) -> IPv4Address:
        address = self.interfaces[0].address
        if not address:
            raise ValueError("A primary address is required")
        return address.ip

    def port(self, index: int) -> str:
        return f"Ethernet{4 * index}" if self.platform == "sonic" else f"eth{index}"

    def static(self) -> list[Route]:
        routes = self.routes.copy()
        if self.gateway:
            routes.append(Route(destination=IPv4Network("0.0.0.0/0"), via=self.gateway))
        return routes

    def lookup(self, dest: IPv4Address) -> tuple[int, IPv4Address] | None:
        connected = [(p.address.network, i) for i, p in enumerate(self.interfaces) if p.address]
        options = [(n.prefixlen, i, dest) for n, i in connected if dest in n]
        for route in self.static():
            if dest in route.destination:
                options.extend(
                    (route.destination.prefixlen, i, route.via)
                    for n, i in connected
                    if route.via in n
                )
        if not options:
            return None
        _, port, hop = max(options, key=lambda entry: entry[0])
        return port, hop


class Link(Config):
    left: Name
    a: Port
    right: Name
    b: Port
    up: StrictBool = True


class Lab(Config):
    nodes: list[Node] = Field(max_length=8)
    links: list[Link] = Field(max_length=12)
    source: Name | None
    running: StrictBool = True

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        nodes = {node.id: node for node in self.nodes}
        addresses = [p.address.ip for node in self.nodes for p in node.interfaces if p.address]
        if (
            len(nodes) != len(self.nodes)
            or len(set(addresses)) != len(addresses)
            or (nodes and self.source not in nodes)
            or (not nodes and self.source is not None)
            or any(not n.interfaces[0].address for n in self.nodes)
        ):
            raise ValueError("Invalid source, device or duplicate IP")
        occupied = set()
        for link in self.links:
            if link.left == link.right:
                raise ValueError("Self link")
            for name, index in ((link.left, link.a), (link.right, link.b)):
                if (
                    name not in nodes
                    or index >= len(nodes[name].interfaces)
                    or (name, index) in occupied
                ):
                    raise ValueError("Unknown or occupied interface")
                occupied.add((name, index))
        return self

    def node(self, name: str | None) -> Node | None:
        return next((n for n in self.nodes if n.id == name), None)

    def peer(self, device: Node, index: int) -> tuple[Node, IPv4Interface] | None:
        local = device.interfaces[index]
        if not local.enabled or not local.address:
            return None
        for link in self.links:
            if not link.up:
                continue
            left, right = (link.left, link.a), (link.right, link.b)
            if (device.id, index) not in (left, right):
                continue
            name, remote = right if left == (device.id, index) else left
            node = self.node(name)
            if node:
                port = node.interfaces[remote]
                if port.address and port.enabled:
                    return node, port.address
        return None

    def path(self, current: Node, dest: Node) -> list[Node]:
        seen = []
        while current.id != dest.id:
            if current in seen or (seen and current.platform == "linux"):
                return []
            seen.append(current)
            route = current.lookup(dest.ip)
            if not route:
                return []
            index, hop = route
            neighbor = self.peer(current, index)
            if not neighbor or neighbor[1].ip != hop:
                return []
            current = neighbor[0]
        return [*seen, dest] if dest.interfaces[0].enabled else []

    def ssh(self, node: Node, command: DiagnosticCommand | None, uptime: int) -> dict:
        data = {"command": command, "truncated": False, "parse_status": "parsed", "exit_status": 0}
        if command in ("interfaces", "interface_addresses"):
            data["interfaces"] = [
                {
                    "name": node.port(i),
                    "admin_status": "up" if p.enabled else "down",
                    "oper_status": "up" if self.peer(node, i) else "down",
                    "addresses": [str(p.address)] if p.address else [],
                }
                for i, p in enumerate(node.interfaces)
            ]
        elif command == "routing_table":
            rows = [
                {
                    "destination": str(p.address.network),
                    "interface": node.port(i),
                    "link_down": not self.peer(node, i),
                }
                for i, p in enumerate(node.interfaces)
                if p.address
            ]
            for r in node.static():
                port = next(
                    (
                        i
                        for i, p in enumerate(node.interfaces)
                        if p.address and r.via in p.address.network
                    ),
                    None,
                )
                rows.append(
                    {
                        "destination": str(r.destination),
                        "gateway": str(r.via),
                        "interface": node.port(port) if port is not None else "unresolved",
                        "link_down": port is None or not self.peer(node, port),
                    }
                )
            data["routes"] = rows
        elif command == "uptime":
            data["uptime_minutes"] = uptime
        else:
            data["build_version"] = "Virtual " + node.platform.value
        return data

    def probe(self, target: Node, req: DiagnosticRequest, uptime: int = 0) -> tuple[str, dict]:
        origin = self.node(self.source)
        if not self.running or not origin:
            raise ValueError("Lab stopped")
        kind = req.diagnostic_type
        if kind == "dns":
            # Resolution uses the lab's name table independently of IP forwarding.
            return (
                ("success", {"ipv4_addresses": [str(target.ip)]})
                if target.dns
                else ("dns_error", {})
            )
        out = self.path(origin, target)
        back = self.path(target, origin)
        hops = {n.id: n for n in out + back}
        rtt = sum(n.latency for n in out + back)
        loss = max((n.loss for n in hops.values()), default=0) if out and back else 100
        if kind == "icmp":
            status = "no_reply" if loss == 100 else "partial_loss" if loss else "success"
            return status, {
                "packets_sent": 100,
                "packets_received": 100 - loss,
                "packet_loss_percent": loss,
                "avg_rtt_ms": rtt if loss < 100 else None,
            }
        if loss == 100:
            return "timeout", {}
        if not target.listener:
            return ("connection_refused" if kind == "tcp" else "connection_error"), {}
        if kind == "tcp":
            return "success", {"connection_time_ms": rtt}
        if not target.auth:
            return "auth_error", {}
        return "success", self.ssh(target, req.command, uptime)


def scenario(name: Scenario) -> Lab:
    if name == "empty":
        return Lab(nodes=[], links=[], source=None)

    def nic(address: str) -> Interface:
        return Interface(address=IPv4Interface(address))

    h1 = Node(
        id="h1",
        platform=DevicePlatform.LINUX,
        x=0,
        y=130,
        interfaces=[nic("10.0.1.2/24")],
        gateway=IPv4Address("10.0.1.1"),
    )
    sw = Node(
        id="sw1",
        platform=DevicePlatform.SONIC,
        x=265,
        y=0,
        interfaces=[nic("10.0.1.1/24"), nic("10.0.2.1/24")],
    )
    h2 = Node(
        id="h2",
        platform=DevicePlatform.LINUX,
        x=530,
        y=130,
        interfaces=[nic("10.0.2.2/24")],
        gateway=IPv4Address("10.0.2.1"),
    )
    links = [Link(left="h1", a=0, right="sw1", b=0), Link(left="sw1", a=1, right="h2", b=0)]
    if name == "link":
        links[1].up = False
    elif name == "route":
        h2.gateway = None
    elif name == "subnet":
        h2.interfaces[0] = nic("10.0.2.2/32")
    elif name == "dns":
        h2.dns = False
    elif name == "refused":
        h2.listener = False
    elif name == "auth":
        h2.auth = False
    elif name == "loss":
        sw.loss, sw.latency = 25, 80
    return Lab(nodes=[h1, sw, h2], links=links, source="h1")
