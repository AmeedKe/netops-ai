"""Read-only dashboard projections and optional serving of the compiled UI."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from math import isfinite
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select

from netops_ai.backend.analysis import WINDOW
from netops_ai.backend.models import Device, DiagnosticRun
from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import DeviceRead, Timestamp
from netops_ai.network import ALLOWED_DIAGNOSTIC_COMMANDS, DiagnosticCommand

DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


class InventoryItem(DeviceRead):
    ssh_commands: list[DiagnosticCommand]
    supports_icmp: bool
    reachability: Literal["reachable", "unconfirmed", "unknown"]
    evidence_id: int | None


class Sample(BaseModel):
    run_id: int
    device_id: str
    completed_at: Timestamp
    diagnostic_type: Literal["tcp", "icmp"]
    latency_ms: float | None
    loss_percent: float | None


class Overview(BaseModel):
    devices: list[InventoryItem]
    samples: list[Sample]
    successful: int
    unsuccessful: int
    provider_enabled: bool


def _number(value: object) -> float | None:
    if type(value) in (int, float) and 0 <= value <= 1e12 and isfinite(value):
        return float(value)
    return None


def overview(
    repository: Repository, hours: int, device_id: str | None, provider_enabled: bool
) -> Overview:
    now = datetime.now(UTC)
    run = DiagnosticRun
    filters = [run.completed_at.between(now - timedelta(hours=hours), now)]
    if device_id:
        filters.append(
            run.device_pk
            == select(Device.id).where(Device.device_id == device_id).scalar_subquery()
        )

    # DNS success and local configuration errors say nothing about reachability.
    latest = (
        select(
            run.device_pk,
            run.id,
            run.status,
            func.row_number()
            .over(partition_by=run.device_pk, order_by=(run.completed_at.desc(), run.id.desc()))
            .label("position"),
        )
        .where(
            run.completed_at.between(now - WINDOW, now),
            run.diagnostic_type.in_(("icmp", "tcp", "ssh")),
            run.status.in_(
                (
                    "success",
                    "partial_loss",
                    "no_reply",
                    "timeout",
                    "connection_refused",
                    "network_error",
                    "connection_error",
                )
            ),
        )
        .subquery()
    )
    with repository.sessions() as session:
        evidence = {
            row.device_pk: row
            for row in session.execute(select(latest).where(latest.c.position == 1))
        }
        devices = []
        for device in session.scalars(select(Device).order_by(Device.id)):
            item = DeviceRead.model_validate(device)
            try:
                IPv4Address(item.host)
                icmp = True
            except ValueError:
                icmp = False
            fact = evidence.get(device.id)
            state = "unknown"
            if fact is not None:
                state = "reachable" if fact.status in ("success", "partial_loss") else "unconfirmed"
            devices.append(
                InventoryItem(
                    **item.model_dump(),
                    ssh_commands=list(ALLOWED_DIAGNOSTIC_COMMANDS[item.platform]),
                    supports_icmp=icmp,
                    reachability=state,
                    evidence_id=fact.id if fact else None,
                )
            )
        total, successful = session.execute(
            select(func.count(run.id), func.count(run.id).filter(run.status == "success")).where(
                *filters
            )
        ).one()
        points = session.execute(
            select(run, Device.device_id)
            .join(Device)
            .where(*filters, run.diagnostic_type.in_(("tcp", "icmp")))
            .order_by(run.completed_at.desc(), run.id.desc())
            .limit(120)
        )
        samples = []
        for row, name in points:
            tcp = row.diagnostic_type == "tcp"
            loss = None if tcp else _number(row.result.get("packet_loss_percent"))
            latency = _number(row.result.get("connection_time_ms" if tcp else "avg_rtt_ms"))
            samples.append(
                Sample(
                    run_id=row.id,
                    device_id=name,
                    completed_at=row.completed_at,
                    diagnostic_type=row.diagnostic_type,
                    latency_ms=latency if row.status in ("success", "partial_loss") else None,
                    loss_percent=loss if loss is not None and loss <= 100 else None,
                )
            )
    return Overview(
        devices=devices,
        samples=samples[::-1],
        successful=successful,
        unsuccessful=total - successful,
        provider_enabled=provider_enabled,
    )


def mount_dashboard(app: FastAPI) -> None:
    """Serve only Vite assets and a fixed HTML shell inside the UI namespace."""
    if not (DIST / "index.html").is_file() or not (DIST / "assets").is_dir():
        return
    app.mount("/dashboard/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/dashboard", include_in_schema=False)
    @app.get("/dashboard/{path:path}", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
