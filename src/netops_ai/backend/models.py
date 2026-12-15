"""Persistent inventory and diagnostic history."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from netops_ai.network import DevicePlatform, DeviceTarget


class Base(DeclarativeBase):
    pass


class DemoSession(Base):
    __tablename__ = "demo_sessions"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("port BETWEEN 1 AND 65535", name="valid_port"),
        CheckConstraint("platform IN ('linux', 'cisco_ios', 'sonic')", name="valid_platform"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(unique=True)
    host: Mapped[str]
    port: Mapped[int]
    platform: Mapped[str]
    username: Mapped[str]
    credential_ref: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    runs: Mapped[list["DiagnosticRun"]] = relationship(back_populates="device")

    def target(self) -> DeviceTarget:
        return DeviceTarget(
            device_id=self.device_id,
            host=self.host,
            port=self.port,
            platform=DevicePlatform(self.platform),
            username=self.username,
            credential_ref=self.credential_ref,
        )


class DiagnosticRun(Base):
    __tablename__ = "diagnostic_runs"
    __table_args__ = (
        CheckConstraint("diagnostic_type IN ('tcp', 'dns', 'icmp', 'ssh')", name="valid_type"),
        CheckConstraint("duration_ms >= 0", name="valid_duration"),
        CheckConstraint("completed_at >= started_at", name="valid_times"),
        Index("ix_runs_device_id", "device_pk", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_pk: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"))
    diagnostic_type: Mapped[str]
    status: Mapped[str]
    result: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    duration_ms: Mapped[float]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    device: Mapped[Device] = relationship(back_populates="runs")
