"""Shared set-up for the repository contract tests."""

from builders import game, state, user, version
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.stats import Attributes
from taleweaver_server.domain.ports import UnitOfWorkFactory


async def setup_game(uow_factory: UnitOfWorkFactory, minutes: int = 0):  # type: ignore[no-untyped-def]
    owner, v = user(f"owner{minutes}"), version(checksum=f"c{minutes}", revision=minutes + 1)
    g = game(owner.id, v, minutes=minutes)
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(g, state(g.id))
        await uow.commit()
    return owner, g


def sheet(id: str, **update: object) -> CharacterSheet:
    return CharacterSheet(id=id, name=id.title(), attributes=Attributes(might=4)).model_copy(
        update=update
    )
