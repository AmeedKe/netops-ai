"""Local FastAPI application factory and safe error boundary."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from netops_ai.backend.dashboard import mount_dashboard
from netops_ai.backend.database import database_engine
from netops_ai.backend.repository import Repository
from netops_ai.backend.routes import routes


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"status": status, "message": message}}, status_code=status)


def create_app(engine: Engine | None = None) -> FastAPI:
    database = engine if engine is not None else database_engine()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if engine is None:
                await run_in_threadpool(database.dispose)

    app = FastAPI(title="NetOpsAI", lifespan=lifespan)
    app.include_router(routes(Repository(database)))
    mount_dashboard(app)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The default validation response can echo submitted secrets.
        return error(422, "Invalid request.")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return error(exc.status_code, exc.detail)

    @app.middleware("http")
    async def protect_errors(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method == "POST" and request.url.path.rstrip("/") == "/assistant/chat":
            length = request.headers.get("content-length", "")
            if "transfer-encoding" in request.headers or not length.isdecimal():
                return error(411, "A fixed request length is required.")
            if len(length) > 5 or int(length) > 4096:
                return error(413, "Assistant request too large.")
        # Catch before the ASGI server can log exceptions with connection details.
        try:
            return await call_next(request)
        except SQLAlchemyError:
            return error(503, "Database unavailable.")
        except Exception:
            return error(500, "Internal server error.")

    return app
