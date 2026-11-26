"""The async SQLAlchemy engine and a cheap liveness probe."""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

__all__ = ["AsyncEngine", "create_db_engine", "database_ok"]  # entrypoints type with AsyncEngine

CONNECT_TIMEOUT_SECONDS = 3


def create_db_engine(url: str) -> AsyncEngine:
    return create_async_engine(
        url, pool_pre_ping=True, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS}
    )


async def database_ok(engine: AsyncEngine, timeout: float = 3.0) -> bool:
    """True when the database answers `SELECT 1` within the timeout."""

    async def probe() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(probe(), timeout)
    except Exception:
        return False
    return True
