from typing import Any

import pytest
from combat_helpers import FixedDice, fighter
from engine_helpers import make_registry
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.combat.actions import (
    AbilityAction,
    AttackAction,
    DefendAction,
    FleeAction,
    IllegalActionError,
    ItemAction,
)
from taleweaver_engine.combat.combatant import ActiveStatus
from taleweaver_engine.combat.engine import CombatEngine
from taleweaver_engine.combat.timeline import delay_ticks
from taleweaver_engine.content import Ability, Item, Status
from taleweaver_engine.dice import Dice

REG = make_registry(
    Ability(
        id="firebolt",
        target="one_enemy",
        cost={"mp": 3},
        effects=[{"damage": {"source": "fire", "power": 6}}],
    ),
    Ability(
        id="drain",
        target="one_enemy",
        effects=[{"damage": {"source": "fire", "power": 2}}, {"heal": {"power": 5, "on": "self"}}],
    ),
    Ability(id="slowpoke", target="self", cost={"cooldown": 2}, effects=[{"heal": {"power": 1}}]),
    Status(id="stun", skip_turn=True),
    Item(
        id="potion",
        slot="consumable",
        value=10,
        use={"target": "self", "effects": [{"heal": {"power": 10}}]},
    ),
)


def hero(**fields: Any) -> CharacterSheet:
    return fighter(
        "hero", agility=5, spirit=3, abilities=("firebolt", "drain", "slowpoke"), **fields
    )


def foe(id: str = "wolf", **fields: Any) -> CharacterSheet:
    return fighter(id, creature_id=id, **fields)


def engine_with(
    party: list[CharacterSheet],
    enemies: list[CharacterSheet],
    *,
    dice: Dice | None = None,
    inventory: dict[str, int] | None = None,
    can_flee: bool = True,
) -> CombatEngine:
    return CombatEngine(
        REG,
        dice or FixedDice([10]),
        party,
        enemies,
        inventory=inventory,
        can_flee=can_flee,
    )


def test_enemy_ids_and_letters() -> None:
    e = engine_with([hero()], [foe(), foe(), foe("goblin")])
    enemies = [(c.id, c.name) for c in e.state.combatants if c.side == "enemy"]
    assert enemies == [("wolf#1", "Wolf A"), ("wolf#2", "Wolf B"), ("goblin#1", "Goblin")]


def test_legal_actions_by_side() -> None:
    e = engine_with([hero()], [foe()], inventory={"potion": 1})
    h, w = e.state.combatants
    party_actions = e.legal_actions(h)
    assert AttackAction("wolf#1") in party_actions
    assert ItemAction("potion", ("hero",)) in party_actions
    assert DefendAction() in party_actions and FleeAction() in party_actions
    enemy_actions = e.legal_actions(w)
    assert not any(isinstance(a, ItemAction | FleeAction) for a in enemy_actions)
    locked = engine_with([hero()], [foe()], can_flee=False)
    assert FleeAction() not in locked.legal_actions(locked.state.combatants[0])


def test_unaffordable_and_cooling_abilities_are_not_legal() -> None:
    e = engine_with([hero(mp=0)], [foe()])
    h = e.state.combatants[0]
    assert not any(
        isinstance(a, AbilityAction) and a.ability == "firebolt" for a in e.legal_actions(h)
    )
    h.cooldowns["slowpoke"] = 1
    assert not any(
        isinstance(a, AbilityAction) and a.ability == "slowpoke" for a in e.legal_actions(h)
    )


def test_illegal_action_raises() -> None:
    e = engine_with([hero()], [foe()])
    with pytest.raises(IllegalActionError):
        e.act(e.state.combatants[0], AttackAction("nobody"))


def test_weakness_halves_delay_and_breaks_once() -> None:
    e = engine_with(
        [hero()],
        [foe(affinities={"fire": "weak"}), foe(affinities={"fire": "weak"})],
        dice=FixedDice([15]),
    )
    actor = e.next_turn()
    assert actor is not None and actor.id == "hero"
    now = e.state.now
    events = e.act(actor, AbilityAction("firebolt", ("wolf#1",)))
    assert [ev.kind for ev in events].count("broken") == 1
    assert e.state.by_id("wolf#1").has_status("broken")
    assert actor.next_turn_at == now + delay_ticks(50, actor.stats().speed)


def test_drain_self_heal_only_when_landed() -> None:
    e = engine_with([hero(hp=10)], [foe()], dice=FixedDice([15]))
    actor = e.next_turn()
    assert actor is not None
    e.dice.values = [1]  # type: ignore[attr-defined]
    e.act(actor, AbilityAction("drain", ("wolf#1",)))
    assert actor.hp == 10
    e2 = engine_with([hero(hp=10)], [foe()], dice=FixedDice([15]))
    actor2 = e2.next_turn()
    assert actor2 is not None
    e2.act(actor2, AbilityAction("drain", ("wolf#1",)))
    assert actor2.hp == 15


def test_skip_turn_status_and_fallen_never_act() -> None:
    e = engine_with([hero()], [foe(), foe("goblin")], dice=FixedDice([10]))
    wolf, goblin = e.state.by_id("wolf#1"), e.state.by_id("goblin#1")
    hero_c = e.state.by_id("hero")
    hero_c.next_turn_at, wolf.next_turn_at, goblin.next_turn_at = 900, 100, 200
    wolf.statuses.append(ActiveStatus(REG.get(Status, "stun"), 1))
    goblin.hp = 0
    actor = e.next_turn()
    assert actor is hero_c
    assert any(ev.kind == "skip" and ev.data["actor"] == "wolf#1" for ev in e.state.log)


def test_victory_and_outcome_event_once() -> None:
    e = engine_with([hero()], [foe(hp=1)], dice=FixedDice([15]))
    actor = e.next_turn()
    assert actor is not None
    e.act(actor, AttackAction("wolf#1"))
    assert e.is_over and e.state.outcome == "victory"
    assert [ev.kind for ev in e.state.log].count("outcome") == 1
    assert e.legal_actions(actor) == []
    assert e.next_turn() is None


def test_engine_copies_inventory_and_never_touches_sheets() -> None:
    inventory = {"potion": 1}
    sheet = hero(hp=10)
    e = engine_with([sheet], [foe()], dice=FixedDice([15]), inventory=inventory)
    actor = e.next_turn()
    assert actor is not None
    e.act(actor, ItemAction("potion", ("hero",)))
    assert inventory == {"potion": 1}
    assert e.state.inventory == {}
    assert sheet.hp == 10 and actor.hp == 20


def test_flee_dc_uses_fastest_enemy() -> None:
    for roll, outcome in ((14, "fled"), (13, None)):
        e = engine_with([fighter("slowhero")], [foe(agility=5), foe("goblin")], dice=FixedDice([1]))
        e.state.by_id("slowhero").next_turn_at = 0
        actor = e.next_turn()
        assert actor is not None and actor.id == "slowhero"
        e.dice.values = [roll]  # type: ignore[attr-defined]
        e.act(actor, FleeAction())  # DC 10 + 5; d20 + agility 1
        assert e.state.outcome == outcome


def test_a_fight_with_one_side_already_down_ends_at_once() -> None:
    fallen = engine_with([hero(hp=0)], [foe()])
    assert fallen.is_over and fallen.state.outcome == "defeat"
    assert fallen.next_turn() is None
    empty = engine_with([hero()], [])
    assert empty.state.outcome == "victory"


SMOKE = Item(
    id="smoke", slot="consumable", value=5, use={"target": "self", "effects": [{"escape": {}}]}
)
RUN = Ability(id="run", target="self", effects=[{"escape": {}}])


def test_escapes_are_not_offered_when_fleeing_is_forbidden() -> None:
    reg = REG.copy()
    reg.add(SMOKE)
    reg.add(RUN)
    sheet = fighter("hero", abilities=("run",))
    locked = CombatEngine(
        reg, FixedDice([10]), [sheet], [foe()], inventory={"smoke": 1}, can_flee=False
    )
    actions = locked.legal_actions(locked.state.combatants[0])
    assert not any(isinstance(a, ItemAction | AbilityAction | FleeAction) for a in actions)
    free = CombatEngine(reg, FixedDice([10]), [sheet], [foe()], inventory={"smoke": 1})
    actions = free.legal_actions(free.state.combatants[0])
    assert ItemAction("smoke", ("hero",)) in actions and AbilityAction("run", ("hero",)) in actions
