"""Run online migrations against the configured local database."""

from alembic import context
from sqlalchemy import Connection

from netops_ai.backend.database import database_engine
from netops_ai.backend.models import Base


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    engine = database_engine()
    try:
        with engine.connect() as conn:
            migrate(conn)
    finally:
        engine.dispose()
