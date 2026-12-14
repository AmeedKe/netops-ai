"""Opt-in PostgreSQL test in a private, transaction-local schema."""

import os
from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from netops_ai.backend import service
from netops_ai.backend.database import database_engine
from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import DiagnosticRequest, HistoryQuery
from netops_ai.network import load_inventory


@pytest.mark.postgres
@pytest.mark.skipif(os.getenv("NETOPS_TEST_POSTGRES") != "1", reason="Opt-in PostgreSQL check")
def test_migrate_import_persist_and_downgrade(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = database_engine()
    schema = "test_" + uuid4().hex
    try:
        with engine.connect() as conn:
            # All DDL and data roll back on connection close, including on assertion failure.
            conn.execute(text(f"CREATE SCHEMA {schema}"))
            conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            assert conn.scalar(text("SELECT current_schema()")) == schema
            config = Config("alembic.ini")
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
            repo = Repository(conn)
            inventory = load_inventory("examples/inventory.example.json")
            assert repo.import_devices(inventory) == len(inventory)
            assert repo.import_devices(inventory) == 0
            check = service.DiagnosticService(repo)
            runner = Mock(side_effect=[("success", {"connection_time_ms": 1.5}), ("timeout", {})])
            monkeypatch.setattr(service, "execute", runner)
            request = DiagnosticRequest(diagnostic_type="tcp")
            first = check.run("local-linux-1", request)
            last = check.run("local-linux-1", request)
            assert first and last and first.started_at.utcoffset() == timedelta(0)
            assert Repository(conn).history(HistoryQuery()) == [last, first]
            assert (
                conn.scalar(text("SELECT pg_typeof(result)::text FROM diagnostic_runs LIMIT 1"))
                == "jsonb"
            )
            command.downgrade(config, "base")
            assert not inspect(conn).has_table("devices", schema=schema)
            assert not inspect(conn).has_table("diagnostic_runs", schema=schema)
    finally:
        engine.dispose()
