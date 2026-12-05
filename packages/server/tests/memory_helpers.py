"""A played game with turns, for the memory and recap tests."""

from uuid import uuid4

from builders import at, game, state, user, version
from fakes import MemoryStore, memory_uow_factory
from taleweaver_server.domain.memory import Fact
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.world import Entity


async def stored_game(store: MemoryStore):  # type: ignore[no-untyped-def]
    owner, v = user(), version()
    g = game(owner.id, v)
    async with memory_uow_factory(store)() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(g, state(g.id))
        await uow.commit()
    return g


def entity(game_id, id: str, kind: str, **update: object) -> Entity:  # type: ignore[no-untyped-def]
    return Entity(
        game_id=game_id,
        id=id,
        kind=kind,
        name=id.title(),
        summary="",
        created_turn=0,
        updated_turn=0,
    ).model_copy(update=update)


async def played(store: MemoryStore, turns: int = 9):  # type: ignore[no-untyped-def]
    """A game with `turns` recorded turns, Wendt, Haske and a secret smuggler."""
    g = await stored_game(store)
    async with memory_uow_factory(store)() as uow:
        for n in range(turns + 1):
            await uow.turns.add(
                TurnRecord(
                    game_id=g.id,
                    number=n,
                    kind="opening" if n == 0 else "action",
                    player_input=f"action {n}",
                    plans=(),
                    results=(),
                    narration=f"narration of turn {n}" + (" Haske nods." if n == 3 else ""),
                    created_at=at(n),
                )
            )
        await uow.entities.put(entity(g.id, "wendt", "place"))
        await uow.entities.put(entity(g.id, "haske", "person"))
        await uow.entities.put(entity(g.id, "smuggler", "person", secret=True))
        await uow.memory.add_fact(
            Fact(
                id=uuid4(),
                game_id=g.id,
                subject_id="haske",
                text="Haske is old",
                secret=False,
                created_turn=0,
            )
        )
        s = await uow.games.get_state(g.id)
        await uow.games.save_state(s.model_copy(update={"turn": turns}))
        await uow.commit()
    return g
