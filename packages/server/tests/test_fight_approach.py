"""Meeting a fight before it starts: the preview, and a try to talk past or slip away that
the rules settle with the fight's own seed."""

import pytest
from fakes import memory_uow_factory
from fight_helpers import Arena, arena
from taleweaver_engine.checks import DCTier
from taleweaver_engine.stats import Attributes
from taleweaver_protocol import ScreenState
from taleweaver_server.application.fight import FightError
from taleweaver_server.application.fight_approach import chance, danger_dc

WOLVES = (("wolf", "", False), ("wolf", "", False))


async def presence(a: Arena, value: int) -> None:
    """Make Mira as persuasive (or not) as `value`."""
    async with memory_uow_factory(a.store)() as uow:
        mira = (await uow.party.members(a.game_id))[0]
        attributes = Attributes(**{**mira.attributes.model_dump(), "presence": value})
        await uow.party.save(a.game_id, mira.model_copy(update={"attributes": attributes}))
        await uow.commit()


async def meet(a: Arena, label: str) -> object:
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None and screen.view.approach
    index = next(c.index for c in screen.view.choices if c.label == label)
    return await a.service.act(a.game_id, a.owner_id, index, -1, a.sink)


def test_the_difficulty_follows_the_danger_and_the_odds_count_ones_and_twenties() -> None:
    assert danger_dc("easy (90% win)") == DCTier.EASY
    assert danger_dc("deadly (5% win)") == DCTier.VERY_HARD
    assert danger_dc("") == DCTier.HARD
    assert chance(0, 12) == 45  # 12 to 20
    assert chance(30, 12) == 95  # a 1 still fails
    assert chance(-30, 12) == 5  # a 20 still succeeds


async def test_a_new_fight_waits_on_its_preview_with_nothing_moved() -> None:
    a = await arena()
    await a.begin(*WOLVES, opened=False)
    shown = a.opening.screen
    assert isinstance(shown, ScreenState)
    view = shown.view
    assert view.approach and view.step == -1 and view.actor == ""
    assert [c.label for c in view.choices] == ["Fight", "Talk them down", "Slip away"]
    assert {c.group for c in view.choices} == {"approach"}
    talk = view.choices[1].detail
    assert talk.startswith("Mira · Presence") and "vs DC 12" in talk and talk.endswith("%")
    assert view.log == []  # no one has moved yet
    pending = await a.pending()
    assert pending is not None and not pending.opened


async def test_a_boss_is_never_talked_down_and_no_slipping_from_a_fight_you_cant_flee() -> None:
    a = await arena()
    await a.begin(("wolf", "", True), opened=False, can_flee=False)
    view = a.opening.screen.view
    assert [c.label for c in view.choices] == ["Fight"]


async def test_meeting_it_head_on_starts_the_fight() -> None:
    a = await arena()
    await a.begin(*WOLVES, opened=False)
    step = await meet(a, "Fight")
    pending = await a.pending()
    assert pending is not None and pending.opened and not pending.ambushed
    assert step.screen.view.step >= 0 and not step.screen.view.approach  # type: ignore[attr-defined]


async def test_a_try_that_works_avoids_the_fight_and_changes_nothing_else() -> None:
    a = await arena()
    await presence(a, 10)
    await a.begin(*WOLVES, opened=False, rating="easy (95% win)")
    step = await meet(a, "Talk them down")
    end = step.ended  # type: ignore[attr-defined]
    assert end is not None and end.outcome == "avoided"
    assert (end.xp, end.loot, end.coins) == (0, (), 0)
    assert end.roll is not None and end.roll.sides[0].name == "Mira"
    assert end.log[0].startswith("Mira — Presence")
    assert step.screen.view.outcome == "avoided"  # type: ignore[attr-defined]
    assert await a.pending() is None


async def test_a_failed_try_lets_the_foes_strike_first() -> None:
    a = await arena()
    await presence(a, 0)
    await a.begin(*WOLVES, opened=False, rating="deadly (5% win)")
    step = await meet(a, "Talk them down")
    pending = await a.pending()
    assert pending is not None and pending.opened and pending.ambushed
    log = step.screen.view.log  # type: ignore[attr-defined]
    assert log[0].startswith("Mira — Presence") and log[0].endswith(": fail")
    assert log[1] == "They aren't fooled, and strike first!"
    assert any(line.startswith("Wolf") for line in log[2:])  # the wolves moved before Mira


async def test_a_try_is_rolled_once_from_the_fights_own_seed() -> None:
    first, second = await arena(), await arena()
    for a in (first, second):
        await presence(a, 3)
        await a.begin(*WOLVES, opened=False, rating="hard (40% win)")
    one = await meet(first, "Slip away")
    two = await meet(second, "Slip away")
    assert one.screen.view.log[:1] == two.screen.view.log[:1]  # type: ignore[attr-defined]


async def test_a_stale_or_unknown_choice_is_refused() -> None:
    a = await arena()
    await a.begin(*WOLVES, opened=False)
    with pytest.raises(FightError, match="out of date"):
        await a.service.act(a.game_id, a.owner_id, 0, 0)
    with pytest.raises(FightError, match="isn't one of the choices"):
        await a.service.act(a.game_id, a.owner_id, 7, -1)


async def test_an_avoided_fight_is_told_after_the_roll_that_avoided_it() -> None:
    from fight_helpers import MODELS
    from llm_fakes import ScriptedLLM

    llm = ScriptedLLM(["You talk them round; the wolves melt into the reeds."], model=MODELS[0])
    a = await arena(llm=llm)
    await presence(a, 10)
    await a.begin(*WOLVES, opened=False, rating="easy (95% win)")
    await meet(a, "Talk them down")
    async with memory_uow_factory(a.store)() as uow:
        story = await uow.story.after(a.game_id, 0)
        turn = await uow.turns.last(a.game_id)
    assert [b.kind for b in story] == ["roll", "narration"]
    assert story[0].roll is not None and story[0].tone == "good"
    assert turn is not None and turn.kind == "fight"
    (_, prompt), *_ = llm.calls
    assert "avoided" in prompt.messages[0].text
