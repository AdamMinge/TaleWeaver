"""Levelling: a staged plan saved all at once, one-point commands, and the camp view."""

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from api_helpers import MemoryApp, memory_app
from fakes import memory_uow_factory
from pack_builders import FIGHT_ENTRIES
from taleweaver_protocol import LevelUpIntent, Panel, ScreenState, StoryBlock
from taleweaver_server.application.games import GameWorld, NewGame
from taleweaver_server.application.levelup import LevelUpError, Staged, camp_view, levelup_view
from taleweaver_server.domain.models import GameStatus

ARROW = "→"


@dataclass
class Hall:
    m: MemoryApp
    game_id: UUID
    owner: Any

    def uow(self) -> Any:
        return memory_uow_factory(self.m.store)()

    async def world(self) -> GameWorld:
        return await self.m.services.load_world.execute(self.game_id, owner_id=self.owner.id)

    async def act(self, action: str = "look", **kw: Any) -> Any:
        intent = LevelUpIntent(member=kw.pop("member", "hero"), action=action, **kw)  # type: ignore[arg-type]
        return await self.m.services.levelup.act(self.game_id, self.owner.id, intent)

    async def command(self, line: str) -> list[Any]:
        name, *args = line.lstrip("/").split()
        return await self.m.services.commands.run(self.game_id, self.owner, name, args)

    async def hero(self, **update: Any) -> Any:
        async with self.uow() as uow:
            hero = await uow.party.hero(self.game_id)
            if update:
                hero = hero.model_copy(update=update)
                await uow.party.save(self.game_id, hero)
                await uow.commit()
            return hero


async def hall(**hero: Any) -> Hall:
    m = memory_app()
    owner = await m.add_user()
    await m.publish_base_pack(FIGHT_ENTRIES)
    game_id = await m.services.create_game.execute(
        NewGame(
            owner_id=owner.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title="T"
        )
    )
    h = Hall(m, game_id, owner)
    await h.hero(
        **(
            {
                "attribute_points": 2,
                "skill_points": 2,
                "ability_picks": 1,
                "known_abilities": ("cleave",),
            }
            | hero
        )
    )
    return h


def row(rows: Any, id: str) -> Any:
    return next(r for r in rows if r.id == id)


async def test_view_counts_points_and_previews_a_staged_plan() -> None:
    h = await hall()
    w = await h.world()
    empty = levelup_view(w, "", Staged.of({}, {}, []))
    assert (empty.attribute_points, empty.skill_points, empty.ability_picks) == (2, 2, 1)
    assert [r.id for r in empty.attributes] == ["might", "agility", "wits", "spirit", "presence"]
    assert [r.name for r in empty.skills] == ["Melee", "Melee (Fencing)", "Persuade"]
    assert [r.id for r in empty.abilities] == ["cleave"]
    assert row(empty.abilities, "cleave").note.startswith("2 MP")
    assert empty.preview == [] and empty.problem == "" and empty.xp == "0/100"
    view = levelup_view(w, "", Staged.of({"might": 2}, {}, []))
    might = row(view.attributes, "might")
    assert (might.value, might.staged, might.can_add) == (4, 2, False)
    assert view.attribute_points == 0 and ("Might", f"4 {ARROW} 6") in view.preview
    assert view.raises == {"might": 2}


async def test_save_applies_all_and_stores_the_line() -> None:
    h = await hall()
    step = await h.act("save", raises={"might": 2}, ranks={"melee": 1}, learn=["cleave"])
    assert [b.text for b in step.blocks] == ["Mira: Might 4→6, Melee 2→3, learns Cleave."]
    hero = await h.hero()
    assert hero.attributes.might == 6 and hero.skills["melee"] == 3 and "cleave" in hero.abilities
    assert (hero.attribute_points, hero.skill_points, hero.ability_picks) == (0, 1, 0)
    assert step.screen.view.done == step.blocks[0].text and step.screen.view.raises == {}


async def test_a_plan_that_does_not_fit_saves_nothing() -> None:
    h = await hall()
    look = await h.act("look", raises={"might": 3})
    assert look.screen.view.problem == "no attribute points left"
    with pytest.raises(LevelUpError, match="no attribute points left"):
        await h.act("save", raises={"might": 3})
    assert (await h.hero()).attributes.might == 4
    with pytest.raises(LevelUpError, match=re.escape("Nothing to save.")):
        await h.act("save")


async def test_caps_and_unknowns() -> None:
    h = await hall()
    hero = await h.hero()
    await h.hero(attributes=hero.attributes.model_copy(update={"might": 10}))
    w = await h.world()
    might = row(levelup_view(w, "", Staged.of({}, {}, [])).attributes, "might")
    assert might.can_add is False and might.note == "max"
    assert "unknown skill" in levelup_view(w, "", Staged.of({}, {"juggling": 1}, [])).problem
    assert "unknown attribute" in levelup_view(w, "", Staged.of({"charm": 1}, {}, [])).problem
    assert "not a known ability" in levelup_view(w, "", Staged.of({}, {}, ["fireball"])).problem
    assert levelup_view(w, "", Staged.of({"agility": -3}, {}, [])).raises == {}


async def test_switching_member_shows_their_points() -> None:
    from taleweaver_engine.character import CharacterSheet
    from taleweaver_engine.stats import Attributes

    h = await hall()
    async with h.uow() as uow:
        await uow.party.add(
            h.game_id,
            CharacterSheet(id="haske", name="Haske", attributes=Attributes(), skill_points=3),
            position=1,
            is_hero=False,
        )
        await uow.commit()
    look = await h.act("look", member="haske")
    view = look.screen.view
    assert view.member == "haske" and (view.attribute_points, view.skill_points) == (0, 3)
    assert view.members == [("hero", "Mira"), ("haske", "Haske")]


async def test_raise_train_learn_commands() -> None:
    h = await hall()
    (raised,) = await h.command("/raise might")
    assert isinstance(raised, StoryBlock) and raised.text == "Mira: Might 4→5."
    (trained,) = await h.command("/train persuade on mira")
    assert trained.text == "Mira: Persuade 0→1."
    (fenced,) = await h.command("/train Melee (Fencing) on Mira")
    assert fenced.text == "Mira: Melee (Fencing) 0→1."
    (vague,) = await h.command("/train mele")
    assert vague.code == "bad_command"
    assert vague.message == "Which skill? Melee, Melee (Fencing)"
    (learned,) = await h.command("/learn Cleave on mira")
    assert learned.text == "Mira: learns Cleave."
    (again,) = await h.command("/raise might on Mira")
    assert again.text == "Mira: Might 5→6."
    (refused,) = await h.command("/raise might")
    assert refused.code == "bad_command" and refused.message == "no attribute points left"


async def test_camp_view() -> None:
    h = await hall()
    await h.hero(hp=30)
    view = camp_view(await h.world())
    (mira,) = view.members
    assert (mira.name, mira.level, mira.hp, mira.xp, mira.points, mira.down) == (
        "Mira",
        1,
        "30/44",
        "0/100",
        5,
        False,
    )
    assert (
        view.when == "Day 1, 08:00" and view.place == "" and view.usable == [f"Potion {chr(0xD7)}2"]
    )
    (reply,) = await h.command("/camp")
    assert isinstance(reply, ScreenState) and reply.screen == "camp"
    (opened,) = await h.command("/levelup")
    assert isinstance(opened, ScreenState) and opened.screen == "levelup"


async def test_refusals_during_a_fight_and_after_the_end() -> None:
    h = await hall()
    async with h.uow() as uow:
        state = await uow.games.get_state(h.game_id)
        await uow.games.save_state(state.model_copy(update={"pending_fight": {"x": 1}}))
        await uow.commit()
    with pytest.raises(LevelUpError, match=re.escape("Not during a fight.")):
        await h.act("look")
    (refused,) = await h.command("/camp")
    assert refused.message == "Not during a fight."
    async with h.uow() as uow:
        await uow.games.save_state(state)
        await uow.games.set_status(h.game_id, GameStatus.ENDED)
        await uow.commit()
    (ended,) = await h.command("/raise might")
    assert ended.message == "This story has ended."
    (party,) = await h.command("/party")  # looking still works
    assert isinstance(party, Panel)
