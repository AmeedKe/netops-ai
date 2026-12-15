"""Release boundaries and deterministic virtual probes. No network or shell access."""

import asyncio
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from unittest.mock import Mock

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from netops_ai.backend import cloud, demo, discovery, provider, service
from netops_ai.backend.app import create_app
from netops_ai.backend.models import Base, DemoSession, Device, DiagnosticRun
from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import DiagnosticRequest
from netops_ai.backend.simulation import Route, scenario
from netops_ai.network import load_inventory

ORIGIN = "https://example.onrender.com"
HEADERS = {"origin": ORIGIN, "x-netopsai": "dashboard"}
ACTION = "/devices/h2/diagnostics"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("NETOPS_MODE", "local")
    monkeypatch.delenv("NETOPS_DISCOVERY", raising=False)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Repository(engine).import_devices(load_inventory("examples/inventory.example.json"))
    yield engine
    engine.dispose()


def visitor(app) -> TestClient:
    return TestClient(app, base_url=ORIGIN, headers=HEADERS)


@pytest.mark.parametrize(
    ("name", "kind", "status"),
    [
        ("healthy", "tcp", "success"),
        ("link", "icmp", "no_reply"),
        ("route", "tcp", "timeout"),
        ("subnet", "icmp", "no_reply"),
        ("dns", "dns", "dns_error"),
        ("refused", "tcp", "connection_refused"),
        ("auth", "ssh", "auth_error"),
        ("loss", "icmp", "partial_loss"),
    ],
)
def test_scenarios_and_recovery(name, kind, status):
    lab = scenario(name)
    h2 = lab.node("h2")
    req = DiagnosticRequest(diagnostic_type=kind, command="interfaces" if kind == "ssh" else None)
    outcome, data = lab.probe(h2, req)
    assert outcome == status
    if name == "loss":
        assert data["packet_loss_percent"] == 25 and data["avg_rtt_ms"] >= 100
    if name == "link":
        lab.links[1].up = True
    elif name == "route":
        h2.routes = [Route.model_validate({"destination": "10.0.1.0/24", "via": "10.0.2.1"})]
    elif name == "subnet":
        h2.interfaces = scenario("healthy").node("h2").interfaces
    elif name == "loss":
        lab.node("sw1").loss = 0
    else:
        h2.listener = h2.auth = h2.dns = True
    assert lab.probe(h2, req)[0] == "success"


def test_interfaces_and_disconnected_paths():
    lab = scenario("healthy")
    h2 = lab.node("h2")
    sw = lab.node("sw1")
    assert lab.path(lab.node("h1"), h2) == lab.nodes
    sw.interfaces[1].enabled = False
    assert not lab.path(lab.node("h1"), h2)
    sw.interfaces[1].enabled = True
    sw.platform = "linux"
    assert not lab.path(lab.node("h1"), h2)
    lab.links = []
    assert not lab.path(lab.node("h1"), h2)


def test_public_has_no_live_capabilities(db: Engine, monkeypatch):
    blocked = Mock(side_effect=AssertionError("live call"))
    for obj, key in [
        (service, "execute"),
        (service, "run_worker"),
        (service, "DiagnosticService"),
        (provider, "configured_provider"),
        (discovery, "tables"),
    ]:
        monkeypatch.setattr(obj, key, blocked)
    monkeypatch.setenv("NETOPS_LLM_ENABLED", "true")
    with visitor(demo.demo_app(db, ORIGIN)) as c:
        assert c.post("/session", json={}).status_code == 200
        assert not c.get("/overview").json()["provider_enabled"]
        for path in (
            "/discovery",
            "/devices/local-linux-1",
            "/docs",
            "/openapi.json",
            "/simulation/devices",
        ):
            assert c.get(path).status_code == 404
        assert c.post("/discovery/import", json={}).status_code == 404
        assert (
            c.post(
                "/devices/local-linux-1/diagnostics", json={"diagnostic_type": "tcp"}
            ).status_code
            == 404
        )
        for field in ("host", "command", "port"):
            response = c.post(ACTION, json={"diagnostic_type": "tcp", field: "private"})
            assert response.status_code == 422 and "private" not in response.text
        assert c.post("/lab/reset/auth", json={}).status_code == 200
        body = {"device_id": "h2", "question": "Run SSH uptime"}
        c.post("/assistant/chat", json=body).raise_for_status()
        assert len(c.get("/diagnostics").json()) == 4
        chat = c.post("/assistant/chat", json=body | {"allow_live_diagnostics": True}).json()
        assert chat["source"] == "deterministic"
        assert chat["executed_tools"][1]["outcome"] == "auth_error"
        check = c.post("/devices/h2/analysis", json={}).json()
        assert check["source"] == "deterministic" and check["possible_root_causes"]
        assert c.get("/lab/findings").json()[0]["device_id"] == "h2"
        assert all(r["result"]["simulated"] for r in c.get("/diagnostics").json())
        assert c.get("/devices").headers["x-netopsai-mode"] == "simulated"
    blocked.assert_not_called()
    with Session(db) as s:
        assert s.scalar(select(DiagnosticRun)) is None
        assert s.scalar(select(Device)).device_id == "local-linux-1"


@pytest.mark.parametrize(
    ("scenario_name", "question", "outcome", "citation"),
    [
        ("route", "Why was the TCP connection refused?", "timeout", "tcp-timeout"),
        ("refused", "Why did the connection time out?", "connection refusal", "tcp-refusal"),
        ("refused", "Why is TCP timing out?", "connection refusal", "tcp-refusal"),
    ],
)
def test_demo_chat_corrects_tcp_assumption(db, scenario_name, question, outcome, citation):
    with visitor(demo.demo_app(db, ORIGIN)) as c:
        c.post("/session", json={}).raise_for_status()
        c.post(f"/lab/reset/{scenario_name}", json={}).raise_for_status()
        run = c.post(ACTION, json={"diagnostic_type": "tcp"}).json()
        body = {"device_id": "h2", "question": question}
        reply = c.post("/assistant/chat", json=body).json()
        assert reply["answer"].startswith(f"Run #{run['run_id']} recorded a TCP {outcome}.")
        assert "timeout" in reply["answer"] and "refusal" in reply["answer"]
        assert [item["id"] for item in reply["citations"]] == [citation]
        assert run["run_id"] in {fact["run_id"] for fact in reply["evidence"]}
        assert all(tool["run_id"] is None for tool in reply["executed_tools"])


def test_isolation_csrf_limits_and_expiry(db: Engine, monkeypatch):
    app = demo.demo_app(db, ORIGIN)
    with visitor(app) as a, visitor(app) as b:
        assert a.get("/devices").status_code == 401
        for headers in ({"origin": "https://attacker.invalid"}, {"x-netopsai": ""}, {"origin": ""}):
            assert a.post("/session", json={}, headers=headers).status_code == 403
        cookie = a.post("/session", json={}).headers["set-cookie"].lower()
        assert all(attr in cookie for attr in ["secure", "httponly", "samesite=strict", "__host-"])
        assert b.post("/session", json={}).status_code == 200
        a.post("/lab/reset/link", json={}).raise_for_status()
        assert a.post(ACTION, json={"diagnostic_type": "tcp"}).json()["status"] == "timeout"
        assert b.get("/lab").json()["links"][1]["up"]
        assert b.get("/diagnostics/9").status_code == 404
        assert (
            b.post(ACTION, headers={"origin": "https://other.invalid"}, json={}).status_code == 403
        )
        assert b.post("/assistant/chat", json={"question": "z" * 5000}).status_code == 413
        monkeypatch.setattr(demo, "MAX_SESSIONS", 2)
        with visitor(app) as third:
            assert third.post("/session", json={}).status_code == 429
        with Session(db) as s, s.begin():
            for row in s.scalars(select(DemoSession)):
                row.expires = datetime.now(UTC) - timedelta(minutes=1)
        assert a.get("/overview").status_code == 401
        assert b.get("/devices").status_code == 401
        with visitor(demo.demo_app(db, ORIGIN)) as fresh:
            assert fresh.post("/session", json={}).status_code == 200
            assert fresh.get("/lab").json()["links"][1]["up"]


def test_editor_validation_pause_and_reset(db):
    with visitor(demo.demo_app(db, ORIGIN)) as c:
        c.post("/session", json={}).raise_for_status()
        lab = c.get("/lab").json()
        for invalid in [
            lab | {"nodes": lab["nodes"] * 3},
            lab | {"links": lab["links"] * 7},
            lab | {"links": lab["links"] * 2},
            lab | {"target": "invalid"},
        ]:
            assert c.put("/lab", json=invalid).status_code == 422
        lab["running"] = False
        c.put("/lab", json=lab).raise_for_status()
        assert c.post(ACTION, json={"diagnostic_type": "tcp"}).status_code == 422
        proposal = {"device_id": "h2", "question": "check tcp", "allow_live_diagnostics": True}
        chat = c.post("/assistant/chat", json=proposal).json()
        assert chat["executed_tools"][1]["outcome"] == "unsupported"
        lab.update(running=True, links=[])
        c.put("/lab", json=lab).raise_for_status()
        assert c.post(ACTION, json={"diagnostic_type": "icmp"}).json()["status"] == "no_reply"
        assert c.post("/lab/reset/empty", json={}).json()["nodes"] == []
        assert c.get("/diagnostics").json() == []


def test_concurrency_limit_precedes_session_access(db):
    sessions = demo.Sessions(db, ORIGIN)
    sessions.active = 8
    downstream = Mock()
    req = Request({"type": "http", "method": "GET", "path": "/lab", "headers": []})
    assert asyncio.run(sessions.handle(req, downstream)).status_code == 429
    downstream.assert_not_called()


def test_record_cap_and_per_session_rate(db):
    with visitor(demo.demo_app(db, ORIGIN)) as c:
        c.post("/session", json={}).raise_for_status()
        for _ in range(51):
            assert c.post(ACTION, json={"diagnostic_type": "tcp"}).status_code == 201
        assert len(c.get("/diagnostics?limit=100").json()) == 50
        for _ in range(8):
            c.get("/devices").raise_for_status()
        assert c.get("/devices").status_code == 429


def test_discovery_is_opt_in_and_approval_rechecks(db, monkeypatch):
    mock = Mock(
        return_value={
            "interfaces": [{"dev": "local", "cidr": "192.168.1.2/24"}],
            "routes": [{"dev": "local", "gateway": "192.168.1.1"}],
            "neighbors": [
                {"dev": "local", "dst": ip, "lladdr": "aa:bb:cc:dd:ee:ff"}
                for ip in ["192.168.1.10", "192.168.2.20", "192.168.1.2", "8.8.8.8"]
            ],
        }
    )
    monkeypatch.setattr(discovery, "tables", mock)
    local = "http://127.0.0.1:8000"
    monkeypatch.setenv("NETOPS_DISCOVERY", "true")
    monkeypatch.delenv("NETOPS_MODE")
    with TestClient(create_app(db)) as c:
        assert c.get("/discovery").status_code == 404
    monkeypatch.setenv("NETOPS_MODE", "local")
    with TestClient(
        create_app(db),
        base_url=local,
        client=("127.0.0.1", 4211),
        headers={"origin": local, "x-netopsai": "dashboard"},
    ) as c:
        assert c.get("/discovery", headers={"origin": "https://other.invalid"}).status_code == 403
        mock.assert_not_called()
        data = c.get("/discovery").json()
        assert len(data["neighbors"]) == 1
        assert data["interfaces"][0]["gateway"] == "192.168.1.1"
        approval = {"approved": True, "address": "192.168.1.10", "platform": "linux"}
        for body in (approval | {"approved": False}, approval | {"address": "192.168.1.5"}):
            assert c.post("/discovery/import", json=body).status_code == 403
        assert c.post("/discovery/import", json=approval).json()["added"] == 1
        assert c.post("/simulation/session", json={}).status_code == 200
        assert c.get("/simulation/devices/lan-192-168-1-10").status_code == 404
        assert c.get("/simulation/discovery").status_code == 404
        assert c.get("/devices/h2").status_code == 404


def test_cloud_fails_closed_and_enforces_tls(monkeypatch):
    monkeypatch.delenv("NETOPS_MODE", raising=False)
    with pytest.raises(ValueError):
        cloud.settings()
    monkeypatch.setenv("NETOPS_MODE", "local")
    with pytest.raises(ValueError):
        cloud.settings()
    monkeypatch.setenv("NETOPS_MODE", "public-demo")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", ORIGIN)
    monkeypatch.setenv("PORT", "10000")
    url = f"postgresql://user:{token_hex(16)}@ep-test.neon.tech/test"
    for bad in (
        url + "?sslmode=disable",
        url + "?host=another",
        url.replace("neon.tech", "localhost"),
    ):
        monkeypatch.setenv("DATABASE_URL", bad)
        with pytest.raises(ValueError):
            cloud.settings()
    monkeypatch.setenv("DATABASE_URL", url + "?sslmode=require")
    _, _, safe = cloud.settings()
    assert safe.query["sslmode"] == "verify-full" and safe.drivername == "postgresql+psycopg"
