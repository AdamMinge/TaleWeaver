"""Alembic environment: online async migrations only."""

import asyncio

from alembic import context
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from taleweaver_server.adapters.db.tables import metadata

target_metadata = metadata
MIGRATE_LOCK = "taleweaver:migrate"


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        # The API and the worker both migrate at start-up: one at a time, the second
        # finds nothing left to do.
        connection.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": MIGRATE_LOCK}
        )
        context.run_migrations()


async def _run_async(url: str) -> None:
    engine = create_async_engine(url)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


asyncio.run(_run_async(context.config.attributes["database_url"]))
