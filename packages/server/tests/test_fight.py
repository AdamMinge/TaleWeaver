"""Fights: stored as moves, replayed, viewed, played and settled."""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest
from builders import FakeClock, fixed_live, user
from fakes import MemoryStore, memory_uow_factory
from llm_fakes import ScriptedLLM
from pack_builders import FIGHT_ENTRIES, pack_files
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.combat import CombatEngine, DefendAction, choose_action
from taleweaver_engine.combat.results import CombatResult
from taleweaver_engine.dice import Dice
from taleweaver_engine.stats import Attributes
from taleweaver_protocol import LootView, ScreenState, ServerMessage, StoryBlock
from taleweaver_server.application.brain.fight_story import FightStory, TacticReply
from taleweaver_server.application.fight import (
    FightError,
    FightService,
    FightStep,
    Move,
    PendingFight,
    rebuild,
    settle,
    setup_fight,
)
from taleweaver_server.application.fight_view import fight_view
from taleweaver_server.application.games import CreateGame, NewGame
from taleweaver_server.application.metering import CheckSpend
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.llm import LLMUnavailableError
from taleweaver_server.domain.models import GameOptions, GameStatus
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus
from taleweaver_server.entrypoints.wiring import model_access

MODELS = ("claude-opus-5-5", "claude-haiku-5-5")


@dataclass
class Sink:
    chunks: list[str] = field(default_factory=list)
    sent: list[ServerMessage] = field(default_factory=list)

    async def chunk(self, text: str) -> None:
        self.chunks.append(text)

    async def send(self, message: ServerMessage) -> None:
        self.sent.append(message)


@dataclass
class Arena:
    store: MemoryStore
    game_id: UUID
    owner_id: UUID
    service: FightService
    opening: Any = None  # the step `start` returned
    sink: Sink = field(default_factory=Sink)

    async def begin(self, *foes: tuple[str, str, bool], can_flee: bool = True) -> PendingFight:
        async with memory_uow_factory(self.store)() as uow:
            await uow.lock_game(self.game_id)
            state = await uow.games.get_state(self.game_id)
            registry = await uow.content.registry(self.game_id)
            fight = setup_fight(
                registry,
                await uow.party.members(self.game_id),
                await uow.inventory.counts(self.game_id),
                list(foes),
                state.dice,
                can_flee=can_flee,
                started_turn=state.turn,
                rating="fair (60% win)",
            )
            self.opening = await self.service.start(uow, self.game_id, fight)
            await uow.commit()
        return fight

    async def pending(self) -> PendingFight | None:
        async with memory_uow_factory(self.store)() as uow:
            state = await uow.games.get_state(self.game_id)
        return PendingFight.model_validate(state.pending_fight) if state.pending_fight else None

    async def choose(self, label: str) -> Any:
        view = await self.service.view(self.game_id, self.owner_id)
        assert view is not None
        index = next(c.index for c in view.view.choices if c.label.startswith(label))
        return await self.service.act(self.game_id, self.owner_id, index, view.view.step, self.sink)

    async def until_over(self, label: str) -> Any:
        if self.opening is not None and self.opening.ended is not None:
            return self.opening  # the foes won before anyone could choose
        for _ in range(200):
            step = await self.choose(label)
            if step.ended is not None:
                return step
        raise AssertionError("the fight never ended")


async def arena(
    *, permadeath: bool = False, tactician: Any = None, llm: ScriptedLLM | None = None
) -> Arena:
    """A game with Mira and no opening; `llm` plays bosses and tells the aftermath."""
    store, clock = MemoryStore(), FakeClock()
    factory = memory_uow_factory(store)
    owner = user()
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(factory, clock).execute(pack_files(entries=FIGHT_ENTRIES))
    game_id = await CreateGame(factory, clock, lambda: 7).execute(
        NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
            options=GameOptions(permadeath=permadeath),
        )
    )
    if llm is not None:
        live = fixed_live(factory, models=MODELS)
        story = FightStory(
            factory,
            model_access(llm, factory, clock, live, CheckSpend(factory, clock, live)),
            clock,
        )
        service = FightService(
            factory, clock, tactician_for=story.tactician, aftermath=story.aftermath
        )
    else:
        tactician_for = (lambda u, g: tactician) if tactician is not None else None
        service = FightService(factory, clock, tactician_for=tactician_for)
    return Arena(store, game_id, owner.id, service)


async def test_view_lists_the_heroes_choices() -> None:
    a = await arena()
    await a.begin(("wolf", "", False), ("wolf", "", False))
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None and screen.screen == "fight"
    view = screen.view
    assert view.actor == "Mira"  # wolves that go first have already moved
    labels = [c.label for c in view.choices]
    assert labels[:2] == ["Attack Wolf A", "Attack Wolf B"] and labels[-2:] == ["Defend", "Flee"]
    assert [c.index for c in view.choices] == list(range(len(labels)))
    assert len(view.next_up) == 8 and view.rating == "fair (60% win)"
    assert {c.side for c in view.combatants} == {"party", "enemy"}


async def test_replay_equals_the_live_engine() -> None:
    a = await arena()
    fight = await a.begin(("wolf", "", False), ("wolf", "", False))
    for _ in range(5):
        step = await a.choose("Defend")
        assert step.ended is None
    stored = await a.pending()
    assert stored is not None
    async with memory_uow_factory(a.store)() as uow:
        registry = await uow.content.registry(a.game_id)
    rebuilt, actor = rebuild(stored, registry)
    # The same fight driven directly: the hero defends five times, wolves follow the policy.
    live = CombatEngine(
        registry,
        Dice.restore(fight.dice),
        list(fight.party),
        list(fight.foes),
        inventory=fight.inventory,
        can_flee=fight.can_flee,
    )
    picks = 0
    while (mover := live.next_turn()) is not None:
        if mover.side == "party":
            if picks == 5:
                break
            live.act(mover, DefendAction())
            picks += 1
        else:
            live.act(mover, choose_action(live, mover))
    assert actor is not None and mover is not None and actor.id == mover.id
    assert [(c.id, c.hp, c.mp, c.next_turn_at) for c in rebuilt.state.combatants] == [
        (c.id, c.hp, c.mp, c.next_turn_at) for c in live.state.combatants
    ]
    assert rebuilt.preview(8) == live.preview(8)
    assert [e.text for e in rebuilt.state.log] == [e.text for e in live.state.log]
    assert rebuilt.dice.snapshot() == live.dice.snapshot()


async def test_bad_choice_and_no_fight_are_fight_errors() -> None:
    a = await arena()
    with pytest.raises(FightError, match="no fight"):
        await a.service.act(a.game_id, a.owner_id, 0, 0)
    await a.begin(("wolf", "", False))
    before = await a.pending()
    assert before is not None
    with pytest.raises(FightError, match="isn't one of the choices"):
        await a.service.act(a.game_id, a.owner_id, 99, len(before.moves))
    assert await a.pending() == before


async def test_a_stale_screen_is_refused_and_changes_nothing() -> None:
    a = await arena()
    await a.begin(("wolf", "", False), ("wolf", "", False))
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None and screen.view.step == len((await a.pending()).moves)  # type: ignore[union-attr]
    await a.choose("Defend")
    before = await a.pending()
    with pytest.raises(FightError, match="out of date"):
        await a.service.act(a.game_id, a.owner_id, 0, screen.view.step)
    assert await a.pending() == before


async def test_victory_gives_xp_loot_coin_and_keeps_the_dice() -> None:
    a = await arena()
    await a.begin(("wolf", "", False))
    for _ in range(200):
        before = await a.pending()
        step = await a.choose("Attack")
        if step.ended is not None:
            break
    end = step.ended
    assert end.outcome == "victory" and end.loot == ("potion",) and end.coins == 5
    assert step.screen.view.outcome == "victory" and step.screen.view.choices == []
    async with memory_uow_factory(a.store)() as uow:
        state = await uow.games.get_state(a.game_id)
        hero = await uow.party.hero(a.game_id)
        bag = await uow.inventory.counts(a.game_id)
        registry = await uow.content.registry(a.game_id)
    assert state.pending_fight is None and state.coins == 55
    assert hero.xp == end.xp == 25 and bag["potion"] == 3
    # The game's dice go on from the fight's last roll (the loot and coin rolls included).
    assert before is not None
    engine, actor = rebuild(before, registry)
    assert actor is not None
    engine.act(actor, engine.legal_actions(actor)[0])
    assert engine.is_over
    engine.result()
    assert state.dice == engine.dice.snapshot()


async def test_fleeing_gives_nothing() -> None:
    a = await arena()
    await a.begin(("wolf", "", False), ("wolf", "", False))
    step = await a.until_over("Flee")
    assert step.ended.outcome in ("fled", "victory", "defeat")
    if step.ended.outcome == "fled":
        assert step.ended.xp == 0 and step.ended.loot == () and step.ended.coins == 0


def sheet(id: str, hp: int | None, xp: int = 0) -> CharacterSheet:
    return CharacterSheet(id=id, name=id.title(), attributes=Attributes(might=4), hp=hp, xp=xp)


def result(outcome: str, *party: CharacterSheet, xp: int = 40) -> CombatResult:
    return CombatResult(
        outcome=outcome,  # type: ignore[arg-type]
        xp=xp if outcome == "victory" else 0,
        loot=(),
        coins=0,
        party=party,
        inventory={},
        known_affinities=frozenset(),
        turns=5,
    )


def test_settle_victory_with_a_fallen_companion_without_permadeath() -> None:
    s = settle(
        result("victory", sheet("hero", 20), sheet("haske", 0)), hero_id="hero", permadeath=False
    )
    by_id = {x.id: x for x in s.sheets}
    assert by_id["hero"].xp == 40 and by_id["haske"].xp == 0  # XP only for who stood
    assert by_id["haske"].hp == 1 and s.removed == () and not s.game_over
    assert s.fallen == ("Haske",)


def test_settle_with_permadeath() -> None:
    gone = settle(
        result("victory", sheet("hero", 20), sheet("haske", 0)), hero_id="hero", permadeath=True
    )
    assert gone.removed == ("haske",) and not gone.game_over
    dead_hero = settle(
        result("victory", sheet("hero", 0), sheet("haske", 5)), hero_id="hero", permadeath=True
    )
    assert dead_hero.game_over
    wiped = settle(result("defeat", sheet("hero", 0)), hero_id="hero", permadeath=True)
    assert wiped.game_over


def test_settle_defeat_without_permadeath_gets_everyone_up() -> None:
    s = settle(
        result("defeat", sheet("hero", 0), sheet("haske", 0)), hero_id="hero", permadeath=False
    )
    assert [x.hp for x in s.sheets] == [1, 1] and not s.game_over


async def test_a_defeat_with_permadeath_ends_the_game() -> None:
    a = await arena(permadeath=True)
    await a.begin(("alpha", "", False), ("alpha", "", False), can_flee=False)
    step = await a.until_over("Defend")
    assert step.ended.outcome == "defeat" and step.ended.game_over
    async with memory_uow_factory(a.store)() as uow:
        game = await uow.games.get(a.game_id)
    assert game is not None and game.status == GameStatus.ENDED


async def test_a_failing_tactician_falls_back_to_the_policy() -> None:
    calls: list[str] = []

    async def broken(engine, boss, legal):  # type: ignore[no-untyped-def]
        calls.append("raise")
        raise RuntimeError("model down")

    async def liar(engine, boss, legal):  # type: ignore[no-untyped-def]
        calls.append("lie")
        return 99, ""

    for tactician in (broken, liar):
        a = await arena(tactician=tactician)
        await a.begin(("wolf", "Pack Leader", True), ("wolf", "", False))
        await a.choose("Defend")
        stored = await a.pending()
        assert stored is not None
        boss_moves = [m for m in stored.moves if m.actor == "wolf#1"]
        assert boss_moves and all(m.by == "policy" for m in boss_moves)
        assert all(m.by == "policy" for m in stored.moves if m.actor == "wolf#2")
    assert calls.count("raise") >= 1 and calls.count("lie") >= 1
    assert calls == sorted(calls, reverse=True)  # only the boss asked: never wolf B


async def test_a_bosses_choice_and_line_survive_the_replay() -> None:
    async def shouter(engine, boss, legal):  # type: ignore[no-untyped-def]
        return 0, "Die!"

    a = await arena(tactician=shouter)
    await a.begin(("wolf", "Pack Leader", True))
    await a.choose("Defend")
    stored = await a.pending()
    assert stored is not None
    boss_moves = [m for m in stored.moves if m.actor == "wolf#1"]
    assert boss_moves and all(m.by == "tactician" and m.say == "Die!" for m in boss_moves)
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None and 'Pack Leader: "Die!"' in screen.view.log


async def add_companion(a: Arena, hp: int = 1) -> None:
    haske = CharacterSheet(id="haske", name="Haske", attributes=Attributes(), hp=hp)
    async with memory_uow_factory(a.store)() as uow:
        await uow.party.add(a.game_id, haske, position=1, is_hero=False)
        await uow.entities.put(
            Entity(
                game_id=a.game_id,
                id="haske",
                kind=EntityKind.PERSON,
                name="Haske",
                summary="a guide",
                sheet=haske,
                created_turn=0,
                updated_turn=0,
            )
        )
        await uow.commit()


@pytest.mark.parametrize("permadeath", [False, True])
async def test_a_fallen_companion_gets_up_or_leaves(permadeath: bool) -> None:
    a = await arena(permadeath=permadeath)
    await add_companion(a)
    await a.begin(("cub", "", False))  # a quick pack hunter: it goes for Haske at 1 HP
    step = await a.until_over("Attack")
    assert step.ended.outcome == "victory" and step.ended.fallen == ("Haske",)
    assert not step.ended.game_over
    async with memory_uow_factory(a.store)() as uow:
        party = {s.id: s for s in await uow.party.members(a.game_id)}
        entity = await uow.entities.get(a.game_id, "haske")
        game = await uow.games.get(a.game_id)
    assert entity is not None and game is not None and game.status == GameStatus.ACTIVE
    if permadeath:
        assert "haske" not in party and entity.status == EntityStatus.GONE
    else:
        assert party["haske"].hp == 1 and party["haske"].xp == 0
        assert entity.status == EntityStatus.ACTIVE


async def test_boss_turns_ask_the_tactician() -> None:
    llm = ScriptedLLM([TacticReply(choice=0, line="Die!")] * 20, model=MODELS[0])
    a = await arena(llm=llm)
    await a.begin(("wolf", "Pack Leader", True))
    await a.choose("Defend")
    stored = await a.pending()
    assert stored is not None
    boss = [m for m in stored.moves if m.actor == "wolf#1"]
    assert boss and all(m.by == "tactician" and m.kind == "attack" for m in boss)
    assert all(m.target == "hero" and m.say == "Die!" for m in boss)
    call, prompt = llm.calls[0]
    assert call.role == "tactician" and call.effort == "low"
    text = prompt.messages[0].text
    assert "0. Attack Mira" in text and "Pack Leader" in text and "Mira" in text
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None and 'Pack Leader: "Die!"' in screen.view.log


async def stored_story(a: Arena) -> list[Any]:
    async with memory_uow_factory(a.store)() as uow:
        return await uow.story.after(a.game_id, 0)


async def test_victory_is_narrated_and_recorded() -> None:
    llm = ScriptedLLM(["The wolf lies still in the reeds."], model=MODELS[0])
    a = await arena(llm=llm)
    await a.begin(("wolf", "", False))
    step = await a.until_over("Attack")
    assert step.ended.outcome == "victory"
    assert "".join(a.sink.chunks) == "The wolf lies still in the reeds."
    story = await stored_story(a)
    assert [(b.kind, b.text) for b in story] == [
        ("change", "+25 XP"),
        ("change", "+1 Potion"),
        ("change", "+5 gold"),
        ("narration", "The wolf lies still in the reeds."),
    ]
    sent = [m for m in a.sink.sent if isinstance(m, StoryBlock)]
    assert [b.text for b in sent] == [b.text for b in story]
    async with memory_uow_factory(a.store)() as uow:
        turn = await uow.turns.last(a.game_id)
        state = await uow.games.get_state(a.game_id)
    assert turn is not None and turn.kind == "fight" and turn.number == 1 == state.turn
    assert turn.narration == "The wolf lies still in the reeds."
    call, prompt = llm.calls[0]
    text = prompt.messages[0].text
    assert call.role == "aftermath" and "victory" in text and "Wolf" in text
    assert "Potion" in text and "Combat ends: victory." in text


async def test_a_failed_aftermath_keeps_the_results_and_says_so_plainly() -> None:
    llm = ScriptedLLM([LLMUnavailableError()], model=MODELS[0])
    a = await arena(llm=llm)
    await a.begin(("wolf", "", False))
    step = await a.until_over("Attack")
    assert step.ended.outcome == "victory"
    story = await stored_story(a)
    assert story[-1].kind == "system" and story[-1].text == "Victory. +25 XP, +1 Potion, +5 gold."
    async with memory_uow_factory(a.store)() as uow:
        turn = await uow.turns.last(a.game_id)
        state = await uow.games.get_state(a.game_id)
        hero = await uow.party.hero(a.game_id)
    assert turn is not None and turn.kind == "fight" and state.pending_fight is None
    assert hero.xp == 25 and state.coins == 55


async def test_first_screen_choices_match_the_stored_fight(uow_factory: Any) -> None:
    """The bag's order survives storage (Postgres JSONB reorders object keys)."""
    clock = FakeClock()
    owner = user()
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(uow_factory, clock).execute(pack_files(entries=FIGHT_ENTRIES))
    game_id = await CreateGame(uow_factory, clock, lambda: 7).execute(
        NewGame(
            owner_id=owner.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title="T"
        )
    )
    service = FightService(uow_factory, clock)
    async with uow_factory() as uow:
        await uow.lock_game(game_id)
        await uow.inventory.change(game_id, "bandage", 1)
        state = await uow.games.get_state(game_id)
        fight = setup_fight(
            await uow.content.registry(game_id),
            await uow.party.members(game_id),
            {"bandage": 1, "potion": 2},  # JSONB gives these back shorter key first
            [("wolf", "", False)],
            state.dice,
            can_flee=True,
            started_turn=0,
            rating="easy",
        )
        first = await service.start(uow, game_id, fight)
        await uow.commit()
    again = await service.view(game_id, owner.id)
    assert again is not None
    assert [c.label for c in again.view.choices] == [c.label for c in first.screen.view.choices]
    assert [c.label for c in again.view.choices if c.label.startswith("Use")] == [
        "Use Bandage on Mira",
        "Use Potion on Mira",
    ]


async def test_a_fight_that_no_longer_replays_is_called_off() -> None:
    a = await arena()
    await a.begin(("wolf", "", False), ("wolf", "", False))
    await a.choose("Defend")
    stored = await a.pending()
    assert stored is not None and stored.moves
    broken = stored.model_copy(
        update={
            "moves": (stored.moves[0].model_copy(update={"actor": "nobody"}), *stored.moves[1:])
        }
    )
    async with memory_uow_factory(a.store)() as uow:
        state = await uow.games.get_state(a.game_id)
        await uow.games.save_state(
            state.model_copy(update={"pending_fight": broken.model_dump(mode="json")})
        )
        await uow.commit()
    with pytest.raises(FightError, match="called off"):
        await a.service.act(a.game_id, a.owner_id, 0, len(broken.moves))
    assert await a.pending() is None
    async with memory_uow_factory(a.store)() as uow:
        after = await uow.games.get_state(a.game_id)
    assert after.dice == state.dice  # nothing of the fight was kept


async def test_viewing_a_fight_that_no_longer_replays_calls_it_off() -> None:
    a = await arena()
    stored = await a.begin(("wolf", "", False))
    async with memory_uow_factory(a.store)() as uow:
        state = await uow.games.get_state(a.game_id)
        bad = stored.model_copy(update={"moves": (Move(actor="nobody", kind="defend"),)})
        await uow.games.save_state(
            state.model_copy(update={"pending_fight": bad.model_dump(mode="json")})
        )
        await uow.commit()
    assert await a.service.view(a.game_id, a.owner_id) is None
    assert await a.pending() is None


async def learn_cleave(a: Arena) -> None:
    async with memory_uow_factory(a.store)() as uow:
        hero = await uow.party.hero(a.game_id)
        await uow.party.save(a.game_id, hero.model_copy(update={"abilities": ("cleave",)}))
        await uow.commit()


async def test_choices_are_grouped_and_detailed() -> None:
    a = await arena()
    await learn_cleave(a)
    await a.begin(("wolf", "", False), ("wolf", "", False))
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None
    view = screen.view
    assert view.kind == "fight"
    assert [c.label for c in view.choices] == [
        "Attack Wolf A",
        "Attack Wolf B",
        "Cleave → all foes",
        "Use Potion on Mira",
        "Defend",
        "Flee",
    ]
    groups = ["actions", "actions", "abilities", "items", "actions", "actions"]
    assert [c.group for c in view.choices] == groups
    details = {c.label: c.detail for c in view.choices}
    assert details["Cleave → all foes"] == "2 MP · cooldown 2 · Strikes every foe."
    assert details["Use Potion on Mira"] == "2 left" and details["Defend"] == ""
    names = {c.id: c.name for c in view.combatants}
    assert [names[i] for i in view.turn_order] == view.next_up


async def test_stacks_known_weaknesses_and_the_log_cap() -> None:
    from taleweaver_engine.combat.combatant import ActiveStatus
    from taleweaver_engine.content import Status

    a = await arena()
    fight = await a.begin(("wolf", "", False))
    async with memory_uow_factory(a.store)() as uow:
        registry = await uow.content.registry(a.game_id)
    stored = await a.pending()
    assert stored is not None
    engine, actor = rebuild(stored, registry)
    hero = engine.state.by_id("hero")
    hero.statuses.append(ActiveStatus(registry.get(Status, "guard"), duration=2, stacks=2))
    engine.state.known_affinities.add(("wolf", "fire"))
    for n in range(40):
        engine.state.emit("note", f"line {n}")
    view = fight_view(engine, actor, fight.model_copy(update={"seen": 0}))
    by_id = {c.id: c for c in view.combatants}
    assert by_id["hero"].statuses == ["Guard \u00d72"]
    assert by_id["wolf#1"].known == ["weak: Fire"] and by_id["hero"].known == []
    assert len(view.log) == 30 and view.log[-1] == "line 39"


async def test_replay_holds_through_cooldowns_and_stuns() -> None:
    a = await arena()
    await learn_cleave(a)
    fight = await a.begin(("howler", "", False), ("howler", "", False))
    picks: list[str] = []
    for wanted in ("Cleave", "Defend", "Defend", "Cleave", "Defend", "Defend", "Defend"):
        screen = await a.service.view(a.game_id, a.owner_id)
        assert screen is not None
        offered = any(c.label.startswith(wanted) for c in screen.view.choices)
        label = wanted if offered else "Defend"  # cleave cooling down
        step = await a.choose(label)
        picks.append(label)
        if step.ended is not None:
            break
    stored = await a.pending()
    assert stored is not None, "the howlers fell too soon for this test"
    assert any(m.kind == "ability" and m.ability == "howl" for m in stored.moves)
    async with memory_uow_factory(a.store)() as uow:
        registry = await uow.content.registry(a.game_id)
    rebuilt, actor = rebuild(stored, registry)
    live = CombatEngine(
        registry,
        Dice.restore(fight.dice),
        list(fight.party),
        list(fight.foes),
        inventory=fight.inventory,
        can_flee=fight.can_flee,
    )
    played = iter([m for m in stored.moves if m.by == "player"])
    while (mover := live.next_turn()) is not None:
        if mover.side == "party":
            move = next(played, None)
            if move is None:
                break
            live.act(mover, move.to_action())
        else:
            live.act(mover, choose_action(live, mover))
    assert actor is not None and mover is not None and actor.id == mover.id
    assert [
        (c.id, c.hp, c.mp, c.next_turn_at, dict(c.cooldowns)) for c in rebuilt.state.combatants
    ] == [(c.id, c.hp, c.mp, c.next_turn_at, dict(c.cooldowns)) for c in live.state.combatants]
    assert [e.text for e in rebuilt.state.log] == [e.text for e in live.state.log]
    assert any(e.kind == "skip" for e in live.state.log)  # someone was stunned


async def test_a_won_fight_sends_the_loot_screen_before_the_aftermath() -> None:
    llm = ScriptedLLM(["The wolf lies still."], model=MODELS[0])
    a = await arena(llm=llm)
    await a.begin(("wolf", "", False))
    await a.until_over("Attack")
    kinds = [
        m.screen if isinstance(m, ScreenState) else m.type
        for m in a.sink.sent
        if not (isinstance(m, ScreenState) and m.screen == "fight" and not m.view.outcome)  # type: ignore[union-attr]
    ]
    assert kinds[:3] == ["fight", "loot", "story"] and kinds[-1] == "turn_done"
    loot = next(m.view for m in a.sink.sent if isinstance(m, ScreenState) and m.screen == "loot")
    assert isinstance(loot, LootView) and (loot.coins, loot.currency) == (5, "gold")
    assert [(i.name, i.count) for i in loot.items] == [("Potion", 1)]
    assert ("Price", "8") in loot.items[0].rows


async def test_a_lost_fight_sends_no_loot() -> None:
    llm = ScriptedLLM(["You fall."], model=MODELS[0])
    a = await arena(llm=llm)
    await a.begin(("alpha", "", False), can_flee=False)
    step: FightStep = await a.until_over("Defend")
    assert step.ended is not None and step.ended.outcome == "defeat"
    assert not [m for m in a.sink.sent if isinstance(m, ScreenState) and m.screen == "loot"]


async def test_a_long_battle_cry_is_cut() -> None:
    async def shouter(engine, boss, legal):  # type: ignore[no-untyped-def]
        return 0, "Raa" * 100

    a = await arena(tactician=shouter)
    await a.begin(("wolf", "Pack Leader", True))
    await a.choose("Defend")
    stored = await a.pending()
    assert stored is not None
    says = [m.say for m in stored.moves if m.say]
    assert says and all(len(s) == 120 for s in says)
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None and screen.view.taunt == f'Pack Leader: "{says[-1]}"'


async def test_the_tactician_and_the_aftermath_use_the_games_models() -> None:
    from test_game_models_helpers import give_models

    llm = ScriptedLLM([TacticReply(choice=0, line="Die!")] * 20 + ["It ends."] * 3, model=MODELS[0])
    a = await arena(llm=llm)
    await give_models(a.store, a.game_id)
    await a.begin(("wolf", "Pack Leader", True))
    await a.until_over("Attack")
    roles = {call.role: call.model for call, _ in llm.calls}
    assert roles["tactician"] == roles["aftermath"] == "claude-sonnet-5-5"  # both main-tier


async def test_the_player_picks_for_companions_too() -> None:
    a = await arena()
    await add_companion(a, hp=40)
    await a.begin(("wolf", "", False))
    actors: set[str] = set()
    for _ in range(40):
        screen = await a.service.view(a.game_id, a.owner_id)
        if screen is None or screen.view.outcome:
            break
        actors.add(screen.view.actor)
        assert screen.view.choices  # whoever acts, the player chooses
        await a.choose("Defend")
    assert {"Mira", "Haske"} <= actors


async def test_plain_aftermath_records_a_fight_turn() -> None:
    from taleweaver_server.application.brain.fight_story import FightStory

    a = await arena()
    story = FightStory(memory_uow_factory(a.store), None, FakeClock())
    service = FightService(memory_uow_factory(a.store), FakeClock(), aftermath=story.aftermath)
    a = Arena(a.store, a.game_id, a.owner_id, service)
    await a.begin(("wolf", "", False))
    step = await a.until_over("Attack")
    assert step.ended.outcome == "victory"
    async with memory_uow_factory(a.store)() as uow:
        turn = await uow.turns.last(a.game_id)
    assert turn is not None and turn.kind == "fight" and turn.narration.startswith("Victory.")


async def test_choices_carry_their_action_and_target() -> None:
    a = await arena()
    async with memory_uow_factory(a.store)() as uow:  # Mira learns an all-foes ability
        hero = await uow.party.hero(a.game_id)
        await uow.party.save(a.game_id, hero.model_copy(update={"abilities": ("cleave",)}))
        await uow.commit()
    await a.begin(("wolf", "", False), ("wolf", "", False))
    screen = await a.service.view(a.game_id, a.owner_id)
    assert screen is not None
    choices = screen.view.choices
    attacks = [c for c in choices if c.action == "attack"]
    assert [(c.action_label, c.target) for c in attacks] == [
        ("Attack", "Wolf A"),
        ("Attack", "Wolf B"),
    ]
    by_label = {c.label: c for c in choices}
    assert (by_label["Defend"].action, by_label["Defend"].target) == ("defend", "")
    assert (by_label["Flee"].action, by_label["Flee"].target) == ("flee", "")
    cleave = next(c for c in choices if c.label.startswith("Cleave"))
    assert (cleave.action, cleave.action_label, cleave.target) == (
        "ability:cleave",
        "Cleave",
        "all foes",
    )


async def test_rated_fills_the_rating_the_same_for_one_seed() -> None:
    from taleweaver_server.application.fight import rated

    a = await arena()
    fight = await a.begin(("wolf", "", False))
    async with memory_uow_factory(a.store)() as uow:
        registry = await uow.content.registry(a.game_id)
    bare = fight.model_copy(update={"rating": ""})
    first, again = rated(bare, registry, 7), rated(bare, registry, 7)
    assert first.rating and first.rating == again.rating
