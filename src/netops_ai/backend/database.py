"""Local configuration and synchronous database connections."""

import os

from dotenv import load_dotenv
from sqlalchemy import URL, Engine, create_engine

from netops_ai.config import ConfigurationError


def database_engine() -> Engine:
    load_dotenv(".env", interpolate=False)
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise ConfigurationError("Set POSTGRES_PASSWORD before starting the backend.")
    try:
        port = int(os.getenv("POSTGRES_PORT") or "55432")
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ConfigurationError("Invalid POSTGRES_PORT.") from None

    url = URL.create(
        "postgresql+psycopg",
        host="127.0.0.1",
        port=port,
        database=os.getenv("POSTGRES_DB") or "netopsai",
        username=os.getenv("POSTGRES_USER") or "netopsai",
        password=password,
    )
    return create_engine(
        url,
        hide_parameters=True,
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=10000 -c timezone=UTC",
        },
    )
