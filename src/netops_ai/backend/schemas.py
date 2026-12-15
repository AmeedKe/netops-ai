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
    diagnostic_type: Literal["tcp", "dns", "icmp", "ssh"] | None = None
    outcome: Literal["success", "unsuccessful"] | None = None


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
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    run_id: int = Field(validation_alias="id")
    device_id: str = Field(validation_alias=AliasPath("device", "device_id"))
    diagnostic_type: str
    status: str
    result: dict[str, Any]
    duration_ms: float
    started_at: Timestamp
    completed_at: Timestamp


Severity = Literal["unknown", "info", "warning", "high"]
Confidence = Literal["low", "medium", "high"]


class AnalysisRequest(BaseModel):
    """Optional empty body. Targets and evidence always come from the database."""

    model_config = ConfigDict(extra="forbid")


class Observation(BaseModel):
    run_id: int
    completed_at: Timestamp
    observation: str


class Hypothesis(BaseModel):
    cause: str
    evidence_ids: list[int]
    confidence: Confidence
    severity: Severity
    recommended_step: str


class Analysis(BaseModel):
    source: Literal["deterministic", "llm_assisted"] = "deterministic"
    conflicting_evidence: bool
    summary: str
    severity: Severity
    confidence: Confidence
    evidence: list[Observation]
    possible_root_causes: list[Hypothesis]
    recommended_steps: list[str]
    missing_information: list[str]
