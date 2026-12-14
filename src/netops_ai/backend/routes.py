"""Synchronous routes run in FastAPI's worker threads."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request

from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import (
    DeviceRead,
    DiagnosticRequest,
    HistoryQuery,
    Pagination,
    RunRead,
)
from netops_ai.backend.service import Busy, DiagnosticService, UnsupportedDiagnostic


def routes(repository: Repository) -> APIRouter:
    router = APIRouter()
    service = DiagnosticService(repository)

    @router.get("/health")
    def health() -> dict[str, str]:
        repository.health()
        return {"status": "ok"}

    @router.get("/devices")
    def devices(page: Annotated[Pagination, Query()]) -> list[DeviceRead]:
        return repository.devices(page)

    @router.get("/devices/{device_id}")
    def device(device_id: str) -> DeviceRead:
        found = repository.device(device_id)
        if found is None:
            raise HTTPException(404, "Device not found.")
        return found

    @router.post("/devices/{device_id}/diagnostics", status_code=201)
    def diagnose(device_id: str, body: DiagnosticRequest, request: Request) -> RunRead:
        if request.query_params:
            raise HTTPException(422, "Query parameters are not supported.")
        try:
            result = service.run(device_id, body)
        except Busy:
            raise HTTPException(429, "Diagnostic capacity reached.") from None
        except UnsupportedDiagnostic:
            raise HTTPException(422, "Unsupported diagnostic for this device.") from None
        if result is None:
            raise HTTPException(404, "Device not found.")
        return result

    @router.get("/diagnostics")
    def history(page: Annotated[HistoryQuery, Query()]) -> list[RunRead]:
        return repository.history(page)

    @router.get("/diagnostics/{run_id}")
    def diagnostic(run_id: Annotated[int, Path(ge=1, le=2**31 - 1)]) -> RunRead:
        found = repository.run(run_id)
        if found is None:
            raise HTTPException(404, "Diagnostic run not found.")
        return found

    return router
