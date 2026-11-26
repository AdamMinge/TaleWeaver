"""The memory keeper's work: embedding memory docs (this file grows with the keeper)."""

from uuid import uuid4

from builders import at, game, state, user, version
from fakes import FakeEmbedder, MemoryStore, memory_uow_factory
from taleweaver_server.application.brain.memory import EmbedDocs
from taleweaver_server.domain.memory import EMBED_DIM, MemoryDoc


async def stored_game(store: MemoryStore):  # type: ignore[no-untyped-def]
    owner, v = user(), version()
    g = game(owner.id, v)
    async with memory_uow_factory(store)() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(g, state(g.id))
        await uow.commit()
    return g


def doc(game_id, text: str, turn: int) -> MemoryDoc:  # type: ignore[no-untyped-def]
    return MemoryDoc(
        id=uuid4(),
        game_id=game_id,
        kind="summary",
        fact_id=None,
        text=text,
        secret=False,
        turn_from=turn,
        turn_to=turn,
        created_at=at(turn),
    )


async def test_embed_docs_fills_missing_vectors_in_batches() -> None:
    store = MemoryStore()
    g = await stored_game(store)
    async with memory_uow_factory(store)() as uow:
        for turn, text in enumerate(["rain", "a debt", "the ferry"], 1):
            await uow.memory.add_summary(doc(g.id, text, turn))
        await uow.commit()
    embedder = FakeEmbedder()
    embed = EmbedDocs(memory_uow_factory(store), embedder)
    assert await embed.execute(batch=2) == 2
    assert len(store.data.embeddings) == 2
    assert all(len(v) == EMBED_DIM for v in store.data.embeddings.values())
    assert await embed.execute(batch=2) == 1
    assert await embed.execute(batch=2) == 0
    assert embedder.calls == [["rain", "a debt"], ["the ferry"]]


async def test_the_embed_job_drains_everything() -> None:
    store = MemoryStore()
    g = await stored_game(store)
    async with memory_uow_factory(store)() as uow:
        for turn in range(1, 6):
            await uow.memory.add_summary(doc(g.id, f"scene {turn}", turn))
        await uow.commit()
    await EmbedDocs(memory_uow_factory(store), FakeEmbedder(), batch=2).handle(None)  # type: ignore[arg-type]
    assert len(store.data.embeddings) == 5
