"""The only public entrypoint. No fallback to local configuration or live routes."""

import os
import re
import sys

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, make_url, text

from netops_ai.backend.dashboard import DIST
from netops_ai.backend.demo import demo_app


def settings() -> tuple[str, int, URL]:
    if os.environ.get("NETOPS_MODE") != "public-demo":
        raise ValueError("Public demo mode required")
    origin = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
    port = int(os.environ.get("PORT", "10000"))
    if not re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com", origin) or not 1 <= port <= 65535:
        raise ValueError("Invalid Render configuration")
    url = make_url(os.environ["DATABASE_URL"])
    if (
        url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}
        or not url.username
        or not url.password
        or not url.database
        or not re.fullmatch(r"[a-z0-9.-]+\.neon\.tech", url.host or "")
        or url.port not in {None, 5432}
        or set(url.query) - {"sslmode", "channel_binding", "sslrootcert"}
        or url.query.get("sslmode", "verify-full") not in ("require", "verify-full")
    ):
        raise ValueError("Invalid Neon configuration")
    # Rebuild the URL so query options cannot redirect connections or weaken verification.
    return (
        origin,
        port,
        url.set(
            drivername="postgresql+psycopg",
            query={
                "sslmode": "verify-full",
                "sslrootcert": "/etc/ssl/certs/ca-certificates.crt",
            },
        ),
    )


def migrate(engine: Engine) -> None:
    config = Config("alembic.ini")
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(9157031)"))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def main() -> None:
    try:
        origin, port, url = settings()
        if not (DIST / "index.html").is_file() or not (DIST / "assets").is_dir():
            raise ValueError("Missing dashboard")
        engine = create_engine(
            url,
            hide_parameters=True,
            pool_pre_ping=True,
            pool_size=2,
            max_overflow=0,
            pool_timeout=5,
            connect_args={
                "connect_timeout": 10,
                "options": "-c statement_timeout=15000 -c timezone=UTC",
            },
        )
        migrate(engine)
        app = demo_app(engine, origin)
    except Exception:
        # Never send libpq, environment values or migration details to public service logs.
        sys.exit(
            "Startup refused. Check demo mode, Render origin, dashboard and Neon TLS/migrations."
        )
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        workers=1,
        access_log=False,
        limit_concurrency=32,
        timeout_keep_alive=5,
        ws="none",
    )


if __name__ == "__main__":
    main()
