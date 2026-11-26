import asyncio

import pytest
from sqlalchemy import text
from taleweaver_server.adapters.db.engine import create_db_engine, database_ok
from taleweaver_server.adapters.db.migrate import migrate


@pytest.mark.docker
async def test_migrate_enables_pgvector(pg_url: str) -> None:
    await asyncio.to_thread(migrate, pg_url)  # Alembic's async env.py calls asyncio.run
    engine = create_db_engine(pg_url)
    async with engine.connect() as c:
        ext = await c.scalar(text("select extname from pg_extension where extname='vector'"))
    await engine.dispose()
    assert ext == "vector"


@pytest.mark.docker
def test_migrate_twice_is_a_no_op(pg_url: str) -> None:
    migrate(pg_url)
    migrate(pg_url)


@pytest.mark.docker
async def test_database_ok_true_when_up(pg_url: str) -> None:
    engine = create_db_engine(pg_url)
    assert await database_ok(engine) is True
    await engine.dispose()


async def test_database_ok_false_when_unreachable() -> None:
    engine = create_db_engine("postgresql+asyncpg://u:p@127.0.0.1:1/none")
    assert await database_ok(engine, timeout=2) is False
    await engine.dispose()
