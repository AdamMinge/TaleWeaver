"""The memory keeper's work: embedding memory docs (this file grows with the keeper)."""

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from builders import FakeClock, at, fixed_live, game, state, user, version
from fakes import FakeEmbedder, MemoryStore, memory_uow_factory
from llm_fakes import ScriptedLLM
from schema_helpers import optional_params, union_params
from taleweaver_server.application.brain.access import ModelAccess
from taleweaver_server.application.brain.memory import (
    EmbedDocs,
    MemoryPass,
    MemoryReply,
)
from taleweaver_server.application.jobs import Postpone
from taleweaver_server.application.metering import CheckSpend
from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.llm import LLMUnavailableError, LLMUsage
from taleweaver_server.domain.memory import EMBED_DIM, Fact, MemoryDoc
from taleweaver_server.domain.models import UsageRecord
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


# --- the memory keeper ------------------------------------------------------------------


MODELS = ("claude-opus-5-5", "claude-haiku-5-5")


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


def reply(**over: Any) -> MemoryReply:
    base: dict[str, Any] = {
        "facts": [{"subject": "haske", "text": "Haske owes the guild money", "secret": False}],
        "superseded": [],
        "entities": [
            {"id": "guild", "kind": "faction", "name": "The Guild", "summary": "", "secret": False}
        ],
        "notes": [{"id": "wendt", "summary": "a flooded river town"}],
        "scene_summary": "Mira reached Wendt and met Haske.",
    }
    return MemoryReply.model_validate(base | over)


def keeper(
    store: MemoryStore, llm: Any, clock: FakeClock | None = None, window: int = 8
) -> MemoryPass:
    clock = clock or FakeClock()
    factory = memory_uow_factory(store)
    live = fixed_live(factory, models=MODELS, window=window)
    spend = CheckSpend(factory, clock, live)
    return MemoryPass(factory, ModelAccess(lambda u, g: llm, spend, live), clock)


def prompt_of(llm: ScriptedLLM) -> str:
    ((_, prompt),) = llm.calls
    return "\n".join(m.text for m in prompt.messages)


async def test_pass_reads_the_oldest_batch_and_moves_the_cursor() -> None:
    store = MemoryStore()
    g = await played(store)
    llm = ScriptedLLM([reply()])
    assert await keeper(store, llm).execute(g.id) is True
    text = prompt_of(llm)
    assert "narration of turn 1" in text and "narration of turn 5" in text
    assert "narration of turn 6" not in text and "narration of turn 0" not in text
    assert llm.calls[0][0].role == "memory" and llm.calls[0][0].model == "claude-haiku-5-5"
    async with memory_uow_factory(store)() as uow:
        state = await uow.games.get_state(g.id)
        facts = [f.text for f in await uow.memory.facts(g.id)]
        (summary,) = await uow.memory.summaries(g.id, 5)
        guild = await uow.entities.get(g.id, "guild")
        wendt = await uow.entities.get(g.id, "wendt")
    assert (state.memory_next, state.memory_failures) == (6, 0)
    assert "Haske owes the guild money" in facts
    assert (summary.turn_from, summary.turn_to) == (1, 5)
    assert guild is not None and wendt is not None and wendt.summary == "a flooded river town"
    assert [j.kind for j in store.data.jobs.values()] == ["embed"]


async def test_bad_items_are_dropped_one_by_one() -> None:
    store = MemoryStore()
    g = await played(store)
    bad = reply(
        facts=[
            {"subject": "nobody", "text": "unknown subject", "secret": False},
            {"subject": "", "text": "   ", "secret": False},
            {"subject": "", "text": "The bridge is out", "secret": False},
            {"subject": "wendt", "text": "Wendt floods", "secret": False},
        ],
        superseded=[
            {"fact_id": str(uuid4()), "text": "foreign"},
            {"fact_id": "not-a-uuid", "text": ""},
        ],
        entities=[{"id": "haske", "kind": "person", "name": "Dup", "summary": "", "secret": False}],
        notes=[{"id": "ghost", "summary": "no such entity"}],
    )
    assert await keeper(store, ScriptedLLM([bad])).execute(g.id) is True
    async with memory_uow_factory(store)() as uow:
        texts = {f.text for f in await uow.memory.facts(g.id)}
        haske = await uow.entities.get(g.id, "haske")
        state = await uow.games.get_state(g.id)
    assert texts == {"Haske is old", "The bridge is out", "Wendt floods"}
    assert haske is not None and haske.name == "Haske" and state.memory_next == 6


async def test_superseding_a_fact() -> None:
    store = MemoryStore()
    g = await played(store)
    async with memory_uow_factory(store)() as uow:
        (old,) = await uow.memory.facts(g.id)
    fix = reply(superseded=[{"fact_id": str(old.id), "text": "Haske is ancient"}], facts=[])
    await keeper(store, ScriptedLLM([fix])).execute(g.id)
    async with memory_uow_factory(store)() as uow:
        facts = await uow.memory.facts(g.id)
    assert [(f.text, f.subject_id) for f in facts] == [("Haske is ancient", "haske")]


async def test_fact_about_a_secret_entity_is_secret() -> None:
    store = MemoryStore()
    g = await played(store)
    told = reply(
        facts=[{"subject": "smuggler", "text": "The smuggler pays Haske", "secret": False}]
    )
    await keeper(store, ScriptedLLM([told])).execute(g.id)
    async with memory_uow_factory(store)() as uow:
        (fact,) = await uow.memory.facts(g.id, subjects={"smuggler"})
    assert fact.secret


class RacingLLM:
    """Answers, but a turn's memory pass already moved the cursor meanwhile."""

    provider = "scripted"

    def __init__(self, store: MemoryStore, game_id: Any) -> None:
        self.store, self.game_id = store, game_id

    async def structured(self, call, prompt, schema, tools=()):  # type: ignore[no-untyped-def]
        from taleweaver_server.domain.llm import Structured

        async with memory_uow_factory(self.store)() as uow:
            s = await uow.games.get_state(self.game_id)
            await uow.games.save_state(s.model_copy(update={"memory_next": 6}))
            await uow.commit()
        return Structured(reply(), (), "claude-haiku-5-5")


async def test_a_moved_cursor_makes_the_pass_a_no_op() -> None:
    store = MemoryStore()
    g = await played(store)
    assert await keeper(store, RacingLLM(store, g.id)).execute(g.id) is False
    async with memory_uow_factory(store)() as uow:
        assert [f.text for f in await uow.memory.facts(g.id)] == ["Haske is old"]


async def test_not_enough_turns_does_nothing_and_calls_no_model() -> None:
    store = MemoryStore()
    g = await played(store, turns=7)
    llm = ScriptedLLM([])
    assert await keeper(store, llm).execute(g.id) is False
    assert llm.calls == []


async def test_a_full_pass_leaves_the_rest_for_later() -> None:
    store = MemoryStore()
    g = await played(store)
    llm = ScriptedLLM([reply()])
    await keeper(store, llm).execute(g.id)
    assert await keeper(store, llm).execute(g.id) is False  # 4 unread: below the window
    assert len(llm.calls) == 1


async def test_model_failure_counts_and_retries() -> None:
    store = MemoryStore()
    g = await played(store)
    with pytest.raises(LLMUnavailableError):
        await keeper(store, ScriptedLLM([LLMUnavailableError()])).execute(g.id)
    async with memory_uow_factory(store)() as uow:
        state = await uow.games.get_state(g.id)
    assert (state.memory_failures, state.memory_next) == (1, 1)


async def test_over_the_spend_limit_postpones() -> None:
    store = MemoryStore()
    g = await played(store)
    clock = FakeClock()
    async with memory_uow_factory(store)() as uow:
        await uow.usage.add(
            UsageRecord(
                id=uuid4(),
                user_id=g.owner_id,
                game_id=g.id,
                role="decide",
                provider="anthropic",
                model="claude-opus-5-5",
                usage=LLMUsage(1, 1),
                cost_usd=Decimal("5"),
                created_at=clock.now,
            )
        )
        await uow.commit()
    llm = ScriptedLLM([])
    with pytest.raises(Postpone) as wait:
        await keeper(store, llm, clock).execute(g.id)
    assert wait.value.until > clock.now and wait.value.until - clock.now <= timedelta(days=1)
    assert llm.calls == []


def test_memory_reply_schema_fits_the_limits() -> None:
    schema = strict_json_schema(MemoryReply)
    assert union_params(schema) == 0 and optional_params(schema) == 0


async def test_the_keeper_reads_only_facts_about_what_the_turns_touch() -> None:
    store = MemoryStore()
    g = await played(store)
    async with memory_uow_factory(store)() as uow:
        from taleweaver_engine.character import CharacterSheet
        from taleweaver_engine.stats import Attributes

        hero = CharacterSheet(id="hero", name="Mira", attributes=Attributes())
        await uow.party.add(g.id, hero, position=0, is_hero=True)
        await uow.entities.put(entity(g.id, "farland", "place"))
        for subject, text in [("farland", "Farland is far away"), ("hero", "Mira owes a debt")]:
            await uow.memory.add_fact(
                Fact(
                    id=uuid4(),
                    game_id=g.id,
                    subject_id=subject,
                    text=text,
                    secret=False,
                    created_turn=0,
                )
            )
        await uow.commit()
    llm = ScriptedLLM([reply()])
    await keeper(store, llm).execute(g.id)
    text = prompt_of(llm)
    assert "Haske is old" in text  # Haske appears in turn 3
    assert "Mira owes a debt" in text  # the party is always in scope
    assert "Farland is far away" not in text


async def test_a_long_scene_summary_is_kept_not_dropped() -> None:
    store = MemoryStore()
    g = await played(store)
    long = "Rain fell on the river all day. " * 25  # ~800 characters
    await keeper(store, ScriptedLLM([reply(scene_summary=long)])).execute(g.id)
    async with memory_uow_factory(store)() as uow:
        (summary,) = await uow.memory.summaries(g.id, 5)
    assert summary.text == long.strip()


async def test_facts_about_the_hero_are_filed_under_the_hero() -> None:
    store = MemoryStore()
    g = await played(store)
    async with memory_uow_factory(store)() as uow:
        from taleweaver_engine.character import CharacterSheet
        from taleweaver_engine.stats import Attributes

        await uow.party.add(
            g.id,
            CharacterSheet(id="hero", name="Mira", attributes=Attributes()),
            position=0,
            is_hero=True,
        )
        await uow.commit()
    llm = ScriptedLLM(
        [reply(facts=[{"subject": "hero", "text": "Mira swore an oath", "secret": False}])]
    )
    await keeper(store, llm).execute(g.id)
    assert "hero: Mira" in prompt_of(llm)
    async with memory_uow_factory(store)() as uow:
        (fact,) = await uow.memory.facts(g.id, subjects={"hero"})
    assert fact.text == "Mira swore an oath"


async def test_a_summary_naming_a_secret_is_kept_secret() -> None:
    store = MemoryStore()
    g = await played(store)
    told = reply(scene_summary="Mira met the Smuggler at the docks.")
    await keeper(store, ScriptedLLM([told])).execute(g.id)
    async with memory_uow_factory(store)() as uow:
        (summary,) = await uow.memory.summaries(g.id, 5)
    assert summary.secret


async def test_a_small_window_never_skips_turns_not_yet_played() -> None:
    store = MemoryStore()
    g = await played(store, turns=2)
    async with memory_uow_factory(store)() as uow:
        state = await uow.games.get_state(g.id)
    assert (state.turn, state.memory_next) == (2, 1)
    llm = ScriptedLLM([reply()])
    assert await keeper(store, llm, window=2).execute(g.id) is True
    async with memory_uow_factory(store)() as uow:
        state = await uow.games.get_state(g.id)
        (summary,) = await uow.memory.summaries(g.id, 5)
    assert state.memory_next == 3  # turn 3 is read by the next pass, not skipped
    assert (summary.turn_from, summary.turn_to) == (1, 2)


async def test_the_memory_pass_uses_the_games_cheap_model() -> None:
    from test_game_models_helpers import give_models

    store = MemoryStore()
    g = await played(store)
    await give_models(store, g.id)
    llm = ScriptedLLM([reply()])
    assert await keeper(store, llm).execute(g.id) is True
    assert llm.calls[0][0].model == "claude-opus-5"
