"""Isolated simulation API. Never construct the live repository, worker or provider."""

import asyncio
import re
import secrets
from collections import deque
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from time import monotonic
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import RequestResponseEndpoint

from netops_ai.assistant.chat import ChatResponse, chat
from netops_ai.assistant.knowledge import KnowledgeIndex
from netops_ai.assistant.tools import ChatRequest, ToolDenied, UnknownDevice
from netops_ai.backend.dashboard import InventoryItem, Overview, mount_dashboard
from netops_ai.backend.models import DemoSession
from netops_ai.backend.schemas import Analysis, DiagnosticRequest, HistoryQuery, Pagination, RunRead
from netops_ai.backend.service import UnsupportedDiagnostic
from netops_ai.backend.simulation import Lab, Scenario, scenario
from netops_ai.backend.virtual import Finding, Snapshot

MAX_SESSIONS = 256
LIFETIME = 3600
LOCAL_ORIGINS = {
    "http://127.0.0.1:8000",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://localhost:5173",
}


def failure(status: int) -> JSONResponse:
    return JSONResponse(
        {"error": {"status": status, "message": "Request unavailable."}}, status_code=status
    )


class Window:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.timestamps: deque[float] = deque()

    def accept(self) -> bool:
        now = monotonic()
        while self.timestamps and self.timestamps[0] <= now - 60:
            self.timestamps.popleft()
        if len(self.timestamps) >= self.limit:
            return False
        self.timestamps.append(now)
        return True


class Sessions:
    """A single process serializes bounded lab turns. No transaction spans an await."""

    def __init__(self, engine: Engine, origin: str | None) -> None:
        self.engine = engine
        self.public = origin is not None
        self.origins = {origin} if origin else LOCAL_ORIGINS
        self.cookie = "__Host-netops" if origin else "netops-simulation"
        self.total = Window(360)
        self.creations = Window(30)
        self.clients: dict[str, Window] = {}
        self.turn = asyncio.Lock()
        self.active = 0
        self.cleanup_at = 0.0

    def open(self, token: str, bootstrap: bool) -> tuple[str, Snapshot, bool] | None:
        now = datetime.now(UTC)
        with Session(self.engine) as db, db.begin():
            if monotonic() >= self.cleanup_at:
                db.execute(delete(DemoSession).where(DemoSession.expires <= now))
                self.cleanup_at = monotonic() + 60
            if re.fullmatch("[A-Za-z0-9_-]{43}", token):
                key = sha256((self.cookie + token).encode()).hexdigest()
                data = db.scalar(
                    select(DemoSession.snapshot).where(
                        DemoSession.digest == key, DemoSession.expires > now
                    )
                )
                if data is not None:
                    return key, Snapshot.model_validate(data), False
            if not bootstrap:
                return None
            if (
                not self.creations.accept()
                or db.scalar(select(func.count()).select_from(DemoSession)) >= MAX_SESSIONS
            ):
                return None
            token = secrets.token_urlsafe(32)
            key = sha256((self.cookie + token).encode()).hexdigest()
            lab = Snapshot(lab=scenario("empty"))
            lab.reset("healthy")
            db.add(
                DemoSession(
                    digest=key,
                    expires=now + timedelta(seconds=LIFETIME),
                    snapshot=lab.model_dump(mode="json"),
                )
            )
            return token, lab, True

    def save(self, key: str, lab: Snapshot) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(DemoSession)
                .where(DemoSession.digest == key)
                .values(snapshot=lab.model_dump(mode="json"))
            )

    async def handle(self, request: Request, call: RequestResponseEndpoint) -> Response:
        path = request.url.path if self.public else request.url.path.removeprefix("/simulation")
        if request.method == "GET" and (
            path in {"/", "/health", "/mode", "/dashboard"} or path.startswith("/dashboard/")
        ):
            return await call(request)
        if request.method not in ("GET", "POST", "PUT"):
            return failure(405)
        if self.active >= 8 or not self.total.accept():
            return failure(429)
        if len(request.scope["query_string"]) > 512 or len(path) > 200:
            return failure(413)
        origin = request.headers.get("origin")
        if origin and origin not in self.origins:
            return failure(403)
        if request.method != "GET":
            if origin not in self.origins or request.headers.get("x-netopsai") != "dashboard":
                return failure(403)
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return failure(415)
        size = request.headers.get("content-length", "0")
        limit = 16384 if path == "/lab" else 4096
        if (
            "transfer-encoding" in request.headers
            or not size.isdecimal()
            or len(size) > 6
            or int(size) > limit
            or (request.method == "GET" and int(size))
        ):
            return failure(413)
        bootstrap = path == "/session" and request.method == "POST"
        self.active += 1
        try:
            if request.method != "GET" and len(await asyncio.wait_for(request.body(), 5)) > limit:
                return failure(413)
            async with self.turn:
                opened = await run_in_threadpool(
                    self.open, request.cookies.get(self.cookie, ""), bootstrap
                )
                if not opened:
                    return failure(429 if bootstrap else 401)
                key, lab, new = opened
                if new:
                    response = JSONResponse({"simulated": True})
                    response.set_cookie(
                        self.cookie,
                        key,
                        max_age=LIFETIME,
                        httponly=True,
                        secure=self.public,
                        samesite="strict",
                        path="/" if self.public else "/simulation",
                    )
                    return response
                if key not in self.clients and len(self.clients) >= MAX_SESSIONS:
                    self.clients.pop(next(iter(self.clients)))
                if not self.clients.setdefault(key, Window(60)).accept():
                    return failure(429)
                request.state.lab = lab
                response = await call(request)
                if request.method != "GET" and not bootstrap and response.status_code < 300:
                    await run_in_threadpool(self.save, key, lab)
                return response
        finally:
            self.active -= 1


def demo_app(engine: Engine, origin: str | None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    sessions = Sessions(engine, origin)
    index = KnowledgeIndex()

    @app.middleware("http")
    async def guard(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            response = await sessions.handle(request, call_next)
        except SQLAlchemyError:
            response = failure(503)
        except Exception:
            response = failure(500)
        response.headers.update(
            {
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": (
                    "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                    "base-uri 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
                ),
                "X-NetOpsAI-Mode": "simulated",
            }
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> Response:
        return failure(422)

    @app.get("/mode")
    def mode() -> dict:
        return {"mode": "public-demo" if origin else "local-simulation", "discovery": False}

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "simulated": True}

    @app.post("/session")
    def existing() -> dict:
        return {"simulated": True}

    @app.get("/lab")
    def graph(request: Request) -> Lab:
        return request.state.lab.lab

    @app.put("/lab")
    def configure(request: Request, body: Lab) -> Lab:
        request.state.lab.configure(body)
        return body

    @app.post("/lab/reset/{name}")
    def reset(request: Request, name: Scenario) -> Lab:
        request.state.lab.reset(name)
        return request.state.lab.lab

    @app.get("/lab/findings")
    def findings(request: Request) -> list[Finding]:
        return request.state.lab.findings

    @app.get("/overview")
    def overview(
        request: Request,
        hours: Annotated[int, Query(ge=1, le=168)] = 24,
        device_id: str | None = None,
    ) -> Overview:
        return request.state.lab.summary(hours, device_id)

    @app.get("/devices")
    def devices(request: Request, page: Annotated[Pagination, Query()]) -> list[InventoryItem]:
        state = request.state.lab
        return [state.item(n) for n in state.lab.nodes[page.offset : page.offset + page.limit]]

    @app.get("/devices/{device_id}")
    def device(request: Request, device_id: str) -> InventoryItem:
        item = request.state.lab.device(device_id)
        if not item:
            raise HTTPException(404)
        return item

    @app.post("/devices/{device_id}/diagnostics", status_code=201)
    def diagnostic(request: Request, device_id: str, body: DiagnosticRequest) -> RunRead:
        if request.query_params:
            raise HTTPException(422)
        try:
            result = request.state.lab.run(device_id, body)
        except UnsupportedDiagnostic:
            raise HTTPException(422) from None
        if not result:
            raise HTTPException(404)
        return result

    @app.get("/diagnostics")
    def history(request: Request, page: Annotated[HistoryQuery, Query()]) -> list[RunRead]:
        rows = [
            r
            for r in request.state.lab.records
            if (not page.device_id or page.device_id == r.device_id)
            and (not page.diagnostic_type or page.diagnostic_type == r.diagnostic_type)
            and (not page.outcome or (page.outcome == "success") == (r.status == "success"))
        ]
        return rows[page.offset : page.offset + page.limit]

    @app.get("/diagnostics/{run_id}")
    def run(request: Request, run_id: int) -> RunRead:
        for row in request.state.lab.records:
            if row.run_id == run_id:
                return row
        raise HTTPException(404)

    @app.post("/devices/{device_id}/analysis")
    def analysis(request: Request, device_id: str) -> Analysis:
        device(request, device_id)
        return request.state.lab.report(device_id)

    @app.post("/assistant/chat")
    async def assistant(request: Request, body: ChatRequest) -> ChatResponse:
        if request.query_params:
            raise HTTPException(422)
        try:
            result = await chat(body, request.state.lab, index, None)
        except UnknownDevice:
            raise HTTPException(404) from None
        except ToolDenied:
            raise HTTPException(422) from None
        return result

    if origin:
        mount_dashboard(app)

        @app.get("/")
        def home() -> RedirectResponse:
            return RedirectResponse("/dashboard/lab")

    return app
