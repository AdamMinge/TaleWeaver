"""The screen services' shared first step: lock the game, load it, refuse when closed."""

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import pack_files
from taleweaver_server.application.games import CreateGame, NewGame, locked_world
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import GameStatus


class ClosedError(DomainError):
    pass


async def test_locked_world_refuses_a_closed_game() -> None:
    store, clock = MemoryStore(), FakeClock()
    factory = memory_uow_factory(store)
    owner = user()
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(factory, clock).execute(pack_files())
    new = NewGame(
        owner_id=owner.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title="T"
    )
    game_id = await CreateGame(factory, clock, lambda: 7).execute(new)
    async with locked_world(factory, game_id, owner.id, ClosedError) as (uow, world):
        assert world.game.id == game_id and uow is not None
    async with factory() as uow:
        await uow.games.set_status(game_id, GameStatus.ENDED)
        await uow.commit()
    with pytest.raises(ClosedError, match="story has ended"):
        async with locked_world(factory, game_id, owner.id, ClosedError):
            pass
