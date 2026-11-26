"""The per-game lock serializes work on one game (Postgres advisory locks)."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from builders import game, state, user, version
from db_helpers import clean_engine
from taleweaver_server.adapters.db.unit_of_work import sql_uow_factory
from taleweaver_server.domain.ports import UnitOfWorkFactory

pytestmark = pytest.mark.docker


@pytest.fixture
async def sql_factory(migrated_url: str) -> AsyncIterator[UnitOfWorkFactory]:
    engine = await clean_engine(migrated_url)
    yield sql_uow_factory(engine)
    await engine.dispose()


async def two_games(factory: UnitOfWorkFactory):  # type: ignore[no-untyped-def]
    owner, v = user(), version()
    a, b = game(owner.id, v), game(owner.id, v)
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(a, state(a.id))
        await uow.games.add(b, state(b.id))
        await uow.commit()
    return a.id, b.id


async def test_second_lock_waits_for_the_first_commit(sql_factory: UnitOfWorkFactory) -> None:
    game_id, _ = await two_games(sql_factory)
    locked, release, acquired = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def first() -> None:
        async with sql_factory() as uow:
            await uow.lock_game(game_id)
            locked.set()
            await release.wait()
            await uow.commit()

    async def second() -> None:
        await locked.wait()
        async with sql_factory() as uow:
            await uow.lock_game(game_id)
            acquired.set()

    tasks = [asyncio.create_task(first()), asyncio.create_task(second())]
    await locked.wait()
    await asyncio.sleep(0.3)
    assert not acquired.is_set()
    release.set()
    await asyncio.wait_for(acquired.wait(), 5)
    await asyncio.gather(*tasks)


async def test_different_games_do_not_block(sql_factory: UnitOfWorkFactory) -> None:
    a, b = await two_games(sql_factory)
    async with sql_factory() as first, sql_factory() as second:
        await first.lock_game(a)
        await asyncio.wait_for(second.lock_game(b), 2)
