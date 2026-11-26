import os
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from db_helpers import clean_engine
from fakes import memory_uow_factory
from taleweaver_server.adapters.db.migrate import migrate
from taleweaver_server.adapters.db.unit_of_work import sql_uow_factory
from taleweaver_server.domain.ports import UnitOfWorkFactory
from testcontainers.community.postgres import PostgresContainer

CORE_TABLES = (
    "users, packs, pack_versions, games, game_content, game_state, party_members, inventory"
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A developer's real .env or TALEWEAVER_* variables never leak into tests."""
    for key in list(os.environ):
        if key.startswith("TALEWEAVER_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with PostgresContainer("pgvector/pgvector:pg17", driver="asyncpg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def migrated_url(pg_url: str) -> str:
    # In a thread: Alembic's env calls asyncio.run, and this may be set up inside a running loop.
    with ThreadPoolExecutor(1) as pool:
        pool.submit(migrate, pg_url).result()
    return pg_url


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.docker)])
async def uow_factory(request: pytest.FixtureRequest) -> AsyncIterator[UnitOfWorkFactory]:
    """Each test using it runs twice: on the in-memory fakes and on Postgres."""
    if request.param == "memory":
        yield memory_uow_factory()
        return
    engine = await clean_engine(request.getfixturevalue("migrated_url"))
    yield sql_uow_factory(engine)
    await engine.dispose()
