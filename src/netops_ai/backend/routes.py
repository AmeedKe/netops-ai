"""Synchronous routes run in FastAPI's worker threads."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request

from netops_ai.assistant.chat import ChatResponse, chat
from netops_ai.assistant.knowledge import KnowledgeIndex
from netops_ai.assistant.tools import ChatRequest, ToolDenied, UnknownDevice
from netops_ai.backend.analysis import analyze
from netops_ai.backend.dashboard import Overview, overview
from netops_ai.backend.provider import configured_provider, explain
from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import (
    Analysis,
    AnalysisRequest,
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
    provider = configured_provider()
    index = KnowledgeIndex()

    @router.get("/overview")
    def summary(
        hours: Annotated[int, Query(ge=1, le=168)] = 24,
        device_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    ) -> Overview:
        """Inventory with 15-minute evidence, windowed counts and recent performance."""
        return overview(repository, hours, device_id, provider is not None)

    @router.post("/assistant/chat")
    async def assistant(body: ChatRequest, request: Request) -> ChatResponse:
        """Answer one troubleshooting question. Live device checks require explicit opt-in."""
        if request.query_params:
            raise HTTPException(422, "Query parameters are not supported.")
        try:
            return await chat(body, service, index, provider)
        except UnknownDevice:
            raise HTTPException(404, "Device not found.") from None
        except ToolDenied:
            raise HTTPException(422, "Tool request denied.") from None
        except TimeoutError:
            raise HTTPException(504, "Assistant time budget exceeded.") from None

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

    @router.post("/devices/{device_id}/analysis")
    def analysis(device_id: str, request: Request, body: AnalysisRequest | None = None) -> Analysis:
        """Analyze stored checks only. No diagnostics or device changes are performed."""
        if request.query_params:
            raise HTTPException(422, "Analysis accepts only the registered device ID.")
        runs = repository.recent(device_id)
        if runs is None:
            raise HTTPException(404, "Device not found.")
        return explain(analyze(runs), provider)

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
