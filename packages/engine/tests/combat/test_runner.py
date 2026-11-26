import pytest
from combat_helpers import FixedDice, fighter
from engine_helpers import make_registry
from taleweaver_engine.character import from_creature
from taleweaver_engine.combat.actions import Action
from taleweaver_engine.combat.combatant import Combatant
from taleweaver_engine.combat.engine import CombatEngine
from taleweaver_engine.combat.policy import choose_action
from taleweaver_engine.combat.runner import run_combat
from taleweaver_engine.combat.state import CombatEvent
from taleweaver_engine.content import Affinity, Attributes, Creature, Item
from taleweaver_engine.dice import Dice
from taleweaver_engine.encounter import rate

PELT = Item(id="pelt", slot="misc", value=4)
WOLF = Creature(
    id="wolf",
    level=2,
    attributes=Attributes(),
    loot=[{"item": "pelt", "chance": 50}],
    coins=(3, 5),
    attack={"source": "pierce", "power": 3},
)
REG = make_registry(PELT, WOLF)


def test_result_requires_end() -> None:
    e = CombatEngine(REG, Dice(1), [fighter("hero")], [from_creature(WOLF, "wolf")])
    with pytest.raises(RuntimeError):
        e.result()


def test_victory_xp_loot_then_coins_roll_order() -> None:
    e = CombatEngine(REG, Dice(1), [fighter("hero")], [from_creature(WOLF, "wolf")])
    e.state.by_id("wolf#1").hp = 0
    e.state.outcome = "victory"
    e.dice = FixedDice([40, 2])
    r = e.result()
    assert (r.outcome, r.xp, r.loot, r.coins) == ("victory", 50, ("pelt",), 4)
    assert [h.label for h in e.dice.history] == ["loot", "coins"]
    assert e.result() is r


def test_defeat_gives_nothing() -> None:
    e = CombatEngine(REG, Dice(1), [fighter("hero")], [from_creature(WOLF, "wolf")])
    e.state.by_id("hero").hp = 0
    e.state.outcome = "defeat"
    r = e.result()
    assert (r.xp, r.loot, r.coins) == (0, (), 0)


def test_result_sheets_are_new_and_callers_unchanged() -> None:
    sheet = fighter("hero", might=5)
    e = CombatEngine(
        REG, Dice(3), [sheet], [from_creature(WOLF, "wolf")], party_controller="policy"
    )
    result = run_combat(e, choose_action)
    assert result is not None
    (after,) = result.party
    assert after is not sheet
    assert sheet.hp is None
    assert after.hp == e.state.by_id("hero").hp


def test_run_combat_delivers_events_in_order() -> None:
    seen: list[CombatEvent] = []
    e = CombatEngine(
        REG,
        Dice(5),
        [fighter("hero", might=5)],
        [from_creature(WOLF, "wolf")],
        party_controller="policy",
    )
    run_combat(e, choose_action, on_event=seen.append)
    assert seen == e.state.log


def test_immune_stalemate_times_out() -> None:
    hero = fighter("hero", affinities={"pierce": "immune"})
    ghost = from_creature(WOLF, "ghost").model_copy(
        update={"affinities": {"blunt": Affinity.IMMUNE, "slash": Affinity.IMMUNE}}
    )
    e = CombatEngine(REG, Dice(2), [hero], [ghost], party_controller="policy", can_flee=False)

    def attack_only(engine: CombatEngine, actor: Combatant) -> Action:
        return engine.legal_actions(actor)[0]

    assert run_combat(e, attack_only, max_turns=50) is None


def test_rating_a_fight_for_a_fallen_party_is_deadly_not_a_crash() -> None:
    assert (
        rate([fighter("hero", hp=0)], [from_creature(WOLF, "wolf")], REG, {}, seed=1, runs=3).label
        == "deadly"
    )
