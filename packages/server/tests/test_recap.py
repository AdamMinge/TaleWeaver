from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from builders import T0, FakeClock, at, fixed_live
from fakes import MemoryStore, memory_uow_factory
from llm_fakes import ScriptedLLM
from memory_helpers import played
from taleweaver_protocol import ServerMessage, StoryBlock
from taleweaver_server.application.brain.access import ModelAccess
from taleweaver_server.application.brain.recap import PrepareRecap, RecapReply, ShowRecap
from taleweaver_server.application.jobs import Postpone
from taleweaver_server.application.metering import CheckSpend
from taleweaver_server.domain.memory import Fact, MemoryDoc

MODELS = ("claude-opus-5-5", "claude-haiku-5-5")
IDLE_LATER = T0 + timedelta(minutes=21)


@dataclass
class Sink:
    sent: list[ServerMessage] = field(default_factory=list)

    async def chunk(self, text: str) -> None:
        return None

    async def send(self, message: ServerMessage) -> None:
        self.sent.append(message)


def preparer(store: MemoryStore, llm: Any, clock: FakeClock) -> PrepareRecap:
    factory = memory_uow_factory(store)
    live = fixed_live(factory, models=MODELS)
    spend = CheckSpend(factory, clock, live)
    return PrepareRecap(factory, ModelAccess(lambda u, g: llm, spend, live), clock)


async def with_memories(store: MemoryStore):  # type: ignore[no-untyped-def]
    g = await played(store, turns=3)
    async with memory_uow_factory(store)() as uow:
        s = await uow.games.get_state(g.id)
        await uow.games.save_state(s.model_copy(update={"location_id": "wendt"}))
        await uow.memory.add_summary(
            MemoryDoc(
                id=uuid4(),
                game_id=g.id,
                kind="summary",
                fact_id=None,
                text="Mira reached Wendt.",
                secret=False,
                turn_from=1,
                turn_to=2,
                created_at=at(2),
            )
        )
        for text, secret, subject in [
            ("Wendt floods every spring", False, "wendt"),
            ("Haske sank the wagons", True, "wendt"),
        ]:
            await uow.memory.add_fact(
                Fact(
                    id=uuid4(),
                    game_id=g.id,
                    subject_id=subject,
                    text=text,
                    secret=secret,
                    created_turn=2,
                )
            )
        await uow.commit()
    return g


def prompt_text(llm: ScriptedLLM) -> str:
    ((_, prompt),) = llm.calls
    return "\n".join(m.text for m in prompt.messages)


async def test_prepare_waits_until_idle() -> None:
    store = MemoryStore()
    g = await with_memories(store)
    llm = ScriptedLLM([])
    with pytest.raises(Postpone) as wait:
        await preparer(store, llm, FakeClock()).execute(g.id)
    assert wait.value.until == T0 + timedelta(minutes=20) and llm.calls == []


async def test_prepare_writes_the_recap_from_non_secret_material() -> None:
    store = MemoryStore()
    g = await with_memories(store)
    llm = ScriptedLLM([RecapReply(text="You reached Wendt, where the river floods.")])
    assert await preparer(store, llm, FakeClock(IDLE_LATER)).execute(g.id) is True
    text = prompt_text(llm)
    assert "Mira reached Wendt." in text and "Wendt floods every spring" in text
    assert "sank the wagons" not in text and "Smuggler" not in text
    assert "narration of turn 3" in text and "narration of turn 1" not in text
    assert llm.calls[0][0].role == "recap" and llm.calls[0][0].model == "claude-haiku-5-5"
    async with memory_uow_factory(store)() as uow:
        state = await uow.games.get_state(g.id)
    assert (state.recap, state.recap_turn) == ("You reached Wendt, where the river floods.", 3)


async def test_prepare_skips_when_already_current_or_no_turns() -> None:
    store = MemoryStore()
    g = await with_memories(store)
    llm = ScriptedLLM([RecapReply(text="Once.")])
    prepare = preparer(store, llm, FakeClock(IDLE_LATER))
    assert await prepare.execute(g.id) is True
    assert await prepare.execute(g.id) is False  # already current
    fresh = await played(MemoryStore(), turns=0)
    assert await preparer(store, llm, FakeClock(IDLE_LATER)).execute(fresh.id) is False
    assert len(llm.calls) == 1


async def test_show_once_per_turn() -> None:
    store = MemoryStore()
    g = await with_memories(store)
    await preparer(store, ScriptedLLM([RecapReply(text="Rain.")]), FakeClock(IDLE_LATER)).execute(
        g.id
    )
    show = ShowRecap(memory_uow_factory(store), FakeClock(IDLE_LATER))
    sink = Sink()
    assert await show.execute(g.id, g.owner_id, sink) is True
    (block,) = sink.sent
    assert isinstance(block, StoryBlock) and block.kind == "system" and block.seq is not None
    assert block.text == "Previously: Rain."
    assert await show.execute(g.id, g.owner_id, Sink()) is False  # already shown


async def test_the_recap_uses_the_games_cheap_model() -> None:
    from game_models_helpers import give_models

    store = MemoryStore()
    g = await with_memories(store)
    await give_models(store, g.id)
    llm = ScriptedLLM([RecapReply(text="You reached Wendt.")])
    assert await preparer(store, llm, FakeClock(IDLE_LATER)).execute(g.id) is True
    assert llm.calls[0][0].model == "claude-opus-5"


async def test_the_recap_never_names_a_secret() -> None:
    store = MemoryStore()
    g = await with_memories(store)  # the smuggler is a secret
    llm = ScriptedLLM([RecapReply(text="The smuggler still waits for you in Wendt.")])
    assert await preparer(store, llm, FakeClock(IDLE_LATER)).execute(g.id) is True
    async with memory_uow_factory(store)() as uow:
        state = await uow.games.get_state(g.id)
    assert state.recap == "Someone still waits for you in Wendt."
