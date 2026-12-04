"""ModelAccess: the GM services' one way to a metered client, the spend check and models."""

from typing import Any
from uuid import uuid4

import pytest
from builders import FakeClock, fixed_live
from fakes import memory_uow_factory
from llm_fakes import ScriptedLLM
from taleweaver_engine.combat.engine import CombatEngine
from taleweaver_engine.dice import Dice
from taleweaver_server.application.brain.access import ModelAccess
from taleweaver_server.application.brain.fight_story import FightStory, TacticReply
from taleweaver_server.application.metering import CheckSpend, SpendLimitError
from taleweaver_server.domain.models import GameOptions
from test_fight import arena
from test_game_models_helpers import game_with

GAME = GameOptions(main_model="claude-sonnet-5-5", cheap_model="claude-opus-5")


def access(llm: Any, daily: str = "2.00") -> ModelAccess:
    factory, clock = memory_uow_factory(), FakeClock()
    live = fixed_live(factory, daily=daily)
    return ModelAccess(lambda u, g: llm, CheckSpend(factory, clock, live), live)


async def test_access_hands_out_the_client_the_check_and_the_games_models() -> None:
    llm = ScriptedLLM([])
    a = access(llm)
    assert a.llm(uuid4(), uuid4()) is llm
    await a.check(uuid4())  # under the limit: nothing happens
    assert a.models(game_with(GAME)) == ("claude-sonnet-5-5", "claude-opus-5")
    assert a.models(game_with(GameOptions())) == a.live.snapshot.models
    with pytest.raises(SpendLimitError):
        await access(llm, daily="0.00").check(uuid4())


def no_database() -> Any:
    raise AssertionError("the tactician read the database")


async def test_the_tactician_needs_no_lookup() -> None:
    a = await arena()
    fight = await a.begin(("wolf", "Pack Leader", True))
    async with memory_uow_factory(a.store)() as uow:
        registry = await uow.content.registry(a.game_id)
    engine = CombatEngine(
        registry,
        Dice.restore(fight.dice),
        list(fight.party),
        list(fight.foes),
        inventory=fight.inventory,
        can_flee=fight.can_flee,
    )
    boss = next(c for c in engine.state.combatants if c.id == "wolf#1")
    llm = ScriptedLLM([TacticReply(choice=0, line="Die!")])
    story = FightStory(no_database, access(llm), FakeClock())
    pick = story.tactician(a.owner_id, game_with(GAME))  # a game that isn't stored
    assert await pick(engine, boss, engine.legal_actions(boss)) == (0, "Die!")
    assert llm.calls[0][0].model == "claude-sonnet-5-5"
