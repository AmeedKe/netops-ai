"""Explicit API fields keep private inventory and authentication data internal."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from netops_ai.network import DevicePlatform, DiagnosticCommand


def as_utc(value: datetime) -> datetime:
    # SQLite in unit tests returns naive datetimes.
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


Timestamp = Annotated[datetime, AfterValidator(as_utc)]


class Pagination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: int = Field(default=0, ge=0, le=2**31 - 1)
    limit: int = Field(default=25, ge=1, le=100)


class HistoryQuery(Pagination):
    device_id: str | None = Field(default=None, min_length=1)


class DiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diagnostic_type: Literal["tcp", "dns", "icmp", "ssh"]
    command: DiagnosticCommand | None = None

    @model_validator(mode="after")
    def check_command(self) -> Self:
        if (self.diagnostic_type == "ssh") != (self.command is not None):
            raise ValueError("Only SSH requires a command.")
        return self


class DeviceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    device_id: str
    host: str
    port: int
    platform: DevicePlatform
    created_at: Timestamp


class RunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    run_id: int = Field(validation_alias="id")
    device_id: str = Field(validation_alias=AliasPath("device", "device_id"))
    diagnostic_type: str
    status: str
    result: dict[str, Any]
    duration_ms: float
    started_at: Timestamp
    completed_at: Timestamp
