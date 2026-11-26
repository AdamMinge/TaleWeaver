"""The async SQLAlchemy engine and a cheap liveness probe."""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

__all__ = ["AsyncEngine", "create_db_engine", "database_ok"]  # entrypoints type with AsyncEngine

CONNECT_TIMEOUT_SECONDS = 3
POOL_SIZE = 10
POOL_OVERFLOW = 10


def create_db_engine(url: str) -> AsyncEngine:
    # A running turn holds one connection (its game lock) for the whole turn, and metering
    # briefly takes a second for each model call: size the pool for both.
    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=POOL_OVERFLOW,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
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
