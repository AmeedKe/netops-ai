"""Deterministic backend tests. All device I/O is replaced by test doubles."""

import json
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from netops_ai.backend import dashboard, service, worker
from netops_ai.backend.app import create_app
from netops_ai.backend.database import database_engine
from netops_ai.backend.import_inventory import main
from netops_ai.backend.models import Base, Device, DiagnosticRun
from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import DiagnosticRequest, HistoryQuery, Pagination
from netops_ai.config import ConfigurationError
from netops_ai.network import (
    ConnectionStatus,
    DevicePlatform,
    DeviceTarget,
    DiagnosticCommand,
    DnsResolutionResult,
    InventoryError,
    PingResult,
    PingStatus,
    SshCommandResult,
    SshStatus,
    TcpCheckResult,
    load_inventory,
)

DEVICE = DeviceTarget("alpha", "127.0.0.1", 2222, DevicePlatform.LINUX, "operator", "ALPHA_KEY")
URL = "/devices/alpha/diagnostics"


@pytest.fixture
def engine() -> Iterator[Engine]:
    db = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(db)
    Repository(db).import_devices(
        {
            "alpha": DEVICE,
            "beta": replace(
                DEVICE, device_id="beta", host="switch.test", platform=DevicePlatform.SONIC
            ),
        }
    )
    try:
        yield db
    finally:
        db.dispose()


@pytest.fixture
def client(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(service, "execute", Mock(side_effect=AssertionError("Unexpected I/O")))
    with TestClient(create_app(engine)) as api:
        yield api


def test_dashboard_assets_and_api_boundaries(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dashboard, "DIST", tmp_path)
    with TestClient(create_app(engine)) as api:
        assert api.get("/dashboard/").status_code == 404
        assert api.get("/health").status_code == 200
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "main.js").write_text("script")
    (tmp_path / "index.html").write_text("shell")
    with TestClient(create_app(engine)) as api:
        assert api.get("/dashboard/devices/alpha").text == "shell"
        assert api.get("/dashboard/assets/main.js").text == "script"
        assert api.get("/dashboard/assets/missing.js").status_code == 404
        assert api.get("/devices/alpha").json()["device_id"] == "alpha"
        assert api.get("/docs").status_code == 200
        assert "/overview" in api.get("/openapi.json").json()["paths"]
        assert api.get("/other").status_code == 404


def test_overview_evidence_and_history_filters(client: TestClient, engine: Engine) -> None:
    now = datetime.now(UTC)
    repo = Repository(engine)

    def save(pk: int, kind: str, status: str, minutes: int, **extra: float) -> int:
        when = now - timedelta(minutes=minutes)
        return repo.save(
            DiagnosticRun(
                device_pk=pk,
                diagnostic_type=kind,
                status=status,
                started_at=when,
                completed_at=when,
                duration_ms=0,
                result=extra,
            )
        ).run_id

    assert client.get("/overview").json()["successful"] == 0
    save(2, "ssh", "success", 16)
    save(2, "dns", "success", 1)
    save(2, "tcp", "success", -10)
    save(1, "tcp", "success", 61)
    first = save(1, "icmp", "partial_loss", 3, avg_rtt_ms=4, packet_loss_percent=25)
    result = client.get("/overview?hours=1")
    assert result.status_code == 200
    assert "operator" not in result.text and "ALPHA_KEY" not in result.text
    data = result.json()
    assert (data["successful"], data["unsuccessful"]) == (2, 1)
    alpha, beta = data["devices"]
    assert alpha["reachability"] == "reachable" and alpha["evidence_id"] == first
    assert beta["reachability"] == "unknown" and beta["evidence_id"] is None
    assert alpha["supports_icmp"] and not beta["supports_icmp"]
    assert "interface_addresses" in beta["ssh_commands"]
    assert "interface_addresses" not in alpha["ssh_commands"]
    assert data["samples"][0]["latency_ms"] == 4
    assert data["samples"][0]["loss_percent"] == 25
    latest = save(1, "tcp", "timeout", 1, connection_time_ms=10)
    detail = client.get("/overview?device_id=alpha&hours=1").json()
    assert detail["devices"][0]["reachability"] == "unconfirmed"
    assert detail["samples"][-1]["latency_ms"] is None
    assert detail["successful"] == 0
    assert client.get("/overview?hours=0").status_code == 422
    filtered = client.get("/diagnostics?device_id=alpha&diagnostic_type=tcp&outcome=unsuccessful")
    assert [r["run_id"] for r in filtered.json()] == [latest]


def test_import_idempotent_and_atomic(engine: Engine) -> None:
    repo = Repository(engine)
    inventory = load_inventory("examples/inventory.example.json")
    assert repo.import_devices(inventory) == 2
    assert repo.import_devices(inventory) == 0
    with pytest.raises(InventoryError):
        repo.import_devices(
            {
                "gamma": replace(DEVICE, device_id="gamma"),
                "alpha": replace(DEVICE, port=443),
            }
        )
    assert repo.target("gamma") is None
    assert repo.target("alpha") == (1, DEVICE)
    assert len(repo.devices(Pagination())) == 4


def test_import_rejects_private_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps({"devices": [dict(asdict(DEVICE), password="sensitive")]}))
    monkeypatch.setattr(sys, "argv", ["import_inventory", str(path)])
    with pytest.raises(SystemExit, match="2"):
        main()
    assert "sensitive" not in capsys.readouterr().err


@pytest.mark.parametrize("fields", [{"port": 0}, {"platform": "other"}, {"device_id": "alpha"}])
def test_constraints(engine: Engine, fields: dict[str, object]) -> None:
    with Session(engine) as db, pytest.raises(IntegrityError):
        db.add(Device(**(asdict(DEVICE) | {"device_id": "gamma"} | fields)))
        db.commit()


def test_database_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("netops_ai.backend.database.load_dotenv", Mock())
    monkeypatch.setenv("POSTGRES_PASSWORD", "")
    with pytest.raises(ConfigurationError):
        database_engine()
    monkeypatch.setenv("POSTGRES_PASSWORD", "opaque:/@%")
    monkeypatch.setenv("POSTGRES_PORT", "55432")
    db = database_engine()
    assert "opaque" not in repr(db)
    assert db.url.host == "127.0.0.1"
    assert db.hide_parameters
    db.dispose()


def test_inventory_and_pagination(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    alpha = client.get("/devices/alpha").json()
    assert set(alpha) == {"device_id", "host", "platform", "port", "created_at"}
    assert alpha["created_at"].endswith("Z")
    assert client.get("/devices?limit=1").json() == [alpha]
    assert client.get("/devices?offset=1").json()[0]["device_id"] == "beta"
    assert client.get("/diagnostics").json() == []


@pytest.mark.parametrize("path", ["/devices/missing", "/diagnostics/99"])
def test_missing(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/devices?limit=0",
        "/devices?offset=-1",
        "/diagnostics?limit=101",
        "/diagnostics/0",
        "/devices?host=elsewhere",
    ],
)
def test_bad_parameters(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 422


@pytest.mark.parametrize(
    ("path", "payload", "status"),
    [
        (URL, {"diagnostic_type": "shutdown"}, 422),
        (URL, {"diagnostic_type": "tcp", "host": "elsewhere"}, 422),
        (URL, {"diagnostic_type": "tcp", "port": 23}, 422),
        (URL, {"diagnostic_type": "ssh", "password": "sensitive"}, 422),
        (URL, {"diagnostic_type": "ssh", "command": "uptime; sensitive"}, 422),
        (URL, {"diagnostic_type": "ssh", "command": "interface_addresses"}, 422),
        (URL, {"diagnostic_type": "dns", "command": "uptime"}, 422),
        (URL, {"diagnostic_type": "ssh"}, 422),
        (URL + "?port=23", {"diagnostic_type": "tcp"}, 422),
        ("/devices/beta/diagnostics", {"diagnostic_type": "icmp"}, 422),
        ("/devices/missing/diagnostics", {"diagnostic_type": "tcp"}, 404),
    ],
)
def test_rejected_requests(
    client: TestClient, path: str, payload: dict[str, object], status: int
) -> None:
    response = client.post(path, json=payload)
    assert response.status_code == status
    assert response.json()["error"]["status"] == status
    assert "sensitive" not in response.text
    assert client.get("/diagnostics").json() == []


def test_persisted_outcomes_without_open_transaction(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = set()
    event.listen(engine, "checkout", lambda conn, *_: active.add(conn))
    event.listen(engine, "checkin", lambda conn, *_: active.remove(conn))
    outcomes = iter([ConnectionStatus.SUCCESS, ConnectionStatus.CONNECTION_REFUSED])

    def check(host: str, port: int) -> TcpCheckResult:
        assert not active
        assert (host, port) == (DEVICE.host, DEVICE.port)
        return TcpCheckResult(host, port, next(outcomes), 1.25, "sensitive")

    monkeypatch.setattr(worker, "check_tcp", check)
    monkeypatch.setattr(service, "execute", worker.diagnose)
    for status in ("success", "connection_refused"):
        response = client.post(URL, json={"diagnostic_type": "tcp"})
        assert response.status_code == 201
        row = response.json()
        assert row["device_id"] == "alpha" and row["status"] == status
        assert row["started_at"].endswith("Z") and row["completed_at"].endswith("Z")
        assert row["duration_ms"] >= 0
        assert row["result"] == {"connection_time_ms": 1.25}
        assert client.get(f"/diagnostics/{row['run_id']}").json() == row
    assert client.get("/diagnostics?limit=1").json() == [row]
    assert client.get("/diagnostics?device_id=beta").json() == []
    assert client.get("/diagnostics?offset=1").json()[0]["status"] == "success"


def test_dns_and_icmp_metrics(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "execute", worker.diagnose)
    dns = DnsResolutionResult("switch.test", ("192.0.2.10",), (), ConnectionStatus.SUCCESS)
    lookup = Mock(return_value=dns)
    monkeypatch.setattr(worker, "resolve_dns", lookup)
    response = client.post("/devices/beta/diagnostics", json={"diagnostic_type": "dns"})
    lookup.assert_called_once_with("switch.test")
    assert response.json()["result"]["ipv4_addresses"] == ["192.0.2.10"]
    ping = PingResult(DEVICE.host, PingStatus.NO_REPLY, 4, 0, 100, error="sensitive")
    monkeypatch.setattr(worker, "check_ping", Mock(return_value=ping))
    response = client.post(URL, json={"diagnostic_type": "icmp"})
    assert response.json()["result"]["packet_loss_percent"] == 100
    assert response.json()["status"] == "no_reply"
    assert "sensitive" not in response.text


def test_ssh_uses_registered_credentials_and_omits_output(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NETOPS_KNOWN_HOSTS_PATH", "known_hosts")
    monkeypatch.setenv("NETOPS_CRED_ALPHA_KEY_PASSWORD", "sensitive")
    ssh = Mock(
        return_value=SshCommandResult(
            "switch.test",
            2222,
            "interface_addresses",
            SshStatus.SUCCESS,
            exit_status=0,
            stdout="sensitive",
            stderr="sensitive",
            error="sensitive",
        )
    )
    monkeypatch.setattr(worker, "run_device_diagnostic", ssh)
    monkeypatch.setattr(service, "execute", worker.diagnose)
    response = client.post(
        "/devices/beta/diagnostics",
        json={"diagnostic_type": "ssh", "command": "interface_addresses"},
    )
    assert response.status_code == 201
    device, command, settings, credentials = ssh.call_args.args
    assert command is DiagnosticCommand.INTERFACE_ADDRESSES
    assert device.platform is DevicePlatform.SONIC
    assert credentials.username == DEVICE.username
    assert credentials.password == "sensitive"
    assert settings.known_hosts_path == Path("known_hosts")
    with Session(engine) as db:
        run = db.scalars(select(DiagnosticRun)).one()
        assert run.result == {
            "command": "interface_addresses",
            "exit_status": 0,
            "truncated": False,
        }
    for private in ("sensitive", DEVICE.credential_ref, DEVICE.username):
        assert private not in response.text


def test_missing_ssh_config(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETOPS_KNOWN_HOSTS_PATH", "")
    monkeypatch.setattr(service, "execute", worker.diagnose)
    response = client.post(URL, json={"diagnostic_type": "ssh", "command": "uptime"})
    assert response.json()["status"] == "configuration_error"


def test_worker_deadline_and_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    run = Mock(side_effect=subprocess.TimeoutExpired("worker", 20))
    monkeypatch.setattr(service, "run_worker", run)
    excluded = {
        "POSTGRES_PASSWORD",
        "NETOPS_CRED_OTHER_PASSWORD",
        "NETOPS_CRED_ALPHA_KEY_PASSWORD",
        "NETOPS_KNOWN_HOSTS_PATH",
        "CLOUD_TOKEN",
        "PYTHONPATH",
        "SSH_AUTH_SOCK",
    }
    for key in excluded:
        monkeypatch.setenv(key, "sensitive")
    monkeypatch.setenv("PATH", "local-tools")
    monkeypatch.setenv("SYSTEMROOT", "local-system")
    assert service.execute(DEVICE, DiagnosticRequest(diagnostic_type="dns")) == ("timeout", {})
    assert run.call_args.kwargs["timeout"] == service.DEADLINE_SECONDS
    env = run.call_args.kwargs["env"]
    assert excluded.isdisjoint(env)
    assert env["PATH"] == "local-tools"
    assert env["SYSTEMROOT"] == "local-system"


def test_ssh_worker_gets_only_selected_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    run = Mock(return_value=b'["auth_error", {}]')
    monkeypatch.setattr(service, "run_worker", run)
    monkeypatch.setenv("NETOPS_CRED_ALPHA_KEY_PASSWORD", "sensitive")
    monkeypatch.setenv("NETOPS_CRED_ALPHA_KEY_KEY_PATH", "key-file")
    monkeypatch.setenv("NETOPS_CRED_ALPHA_KEY_PASSPHRASE", "sensitive")
    monkeypatch.setenv("NETOPS_KNOWN_HOSTS_PATH", "trusted-hosts")
    monkeypatch.setenv("NETOPS_SSH_CONNECT_TIMEOUT", "3")
    monkeypatch.setenv("NETOPS_CRED_OTHER_PASSWORD", "unrelated")
    monkeypatch.setenv("NETOPS_SSH_UNRELATED_TOKEN", "unrelated")
    monkeypatch.setenv("CLOUD_TOKEN", "unrelated")
    request = DiagnosticRequest(diagnostic_type="ssh", command=DiagnosticCommand.UPTIME)
    device = replace(DEVICE, credential_ref="alpha-key")
    assert service.execute(device, request) == ("auth_error", {})
    env = run.call_args.kwargs["env"]
    assert env["NETOPS_CRED_ALPHA_KEY_PASSWORD"] == "sensitive"
    assert env["NETOPS_CRED_ALPHA_KEY_KEY_PATH"] == "key-file"
    assert env["NETOPS_CRED_ALPHA_KEY_PASSPHRASE"] == "sensitive"
    assert env["NETOPS_KNOWN_HOSTS_PATH"] == "trusted-hosts"
    assert env["NETOPS_SSH_CONNECT_TIMEOUT"] == "3"
    assert "NETOPS_CRED_OTHER_PASSWORD" not in env
    assert "NETOPS_SSH_UNRELATED_TOKEN" not in env
    assert "CLOUD_TOKEN" not in env
    assert b"sensitive" not in run.call_args.kwargs["payload"]
    assert "sensitive" not in str(run.call_args.args)


def test_real_worker_starts_with_minimal_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Missing SSH configuration stops the real worker before any network I/O.
    monkeypatch.delenv("NETOPS_KNOWN_HOSTS_PATH", raising=False)
    request = DiagnosticRequest(diagnostic_type="ssh", command=DiagnosticCommand.UPTIME)
    assert service.execute(DEVICE, request) == ("configuration_error", {})


def test_capacity_and_release(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "MAX_CONCURRENT", 1)
    with TestClient(create_app(engine)) as api:
        payload = {"diagnostic_type": "tcp"}

        def busy(*args: object) -> tuple[str, dict]:
            assert api.post(URL, json=payload).status_code == 429
            return "timeout", {}

        monkeypatch.setattr(service, "execute", busy)
        for _ in range(2):
            assert api.post(URL, json=payload).json()["status"] == "timeout"
    assert len(Repository(engine).history(HistoryQuery())) == 2


@pytest.mark.parametrize("method", ["health", "save"])
def test_database_error(client: TestClient, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    failure = OperationalError("sensitive", {}, RuntimeError("sensitive"))
    monkeypatch.setattr(Repository, method, Mock(side_effect=failure))
    monkeypatch.setattr(service, "execute", Mock(return_value=("success", {})))
    response = (
        client.get("/health")
        if method == "health"
        else client.post(URL, json={"diagnostic_type": "tcp"})
    )
    assert response.status_code == 503
    assert "sensitive" not in response.text
    assert client.get("/diagnostics").json() == []


def test_sanitize_internal_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(service, "execute", Mock(side_effect=RuntimeError("sensitive")))
    response = client.post(URL, json={"diagnostic_type": "tcp"})
    assert response.status_code == 500
    assert "sensitive" not in response.text
    assert "sensitive" not in caplog.text
