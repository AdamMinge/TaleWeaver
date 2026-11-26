from combat_helpers import FixedDice, fighter
from engine_helpers import make_registry
from taleweaver_engine.combat.actions import AbilityAction, AttackAction
from taleweaver_engine.combat.engine import CombatEngine
from taleweaver_engine.combat.policy import choose_action
from taleweaver_engine.content import Ability

REG = make_registry(
    Ability(id="mend", target="one_ally", effects=[{"heal": {"power": 5}}]),
    Ability(id="big_mend", target="one_ally", effects=[{"heal": {"power": 9}}]),
    Ability(
        id="firebolt", target="one_enemy", effects=[{"damage": {"source": "fire", "power": 6}}]
    ),
)


def engine(party, enemies, dice=None):  # type: ignore[no-untyped-def]
    return CombatEngine(REG, dice or FixedDice([10]), party, enemies, party_controller="policy")


def test_policy_heals_neediest_ally_with_the_biggest_heal() -> None:
    e = engine(
        [fighter("cleric", abilities=("mend", "big_mend")), fighter("a"), fighter("b")],
        [fighter("wolf")],
    )
    cleric, a, b = e.state.combatants[:3]
    a.hp = a.stats().max_hp * 30 // 100
    b.hp = b.stats().max_hp * 35 // 100
    assert choose_action(e, cleric) == AbilityAction("big_mend", ("a",))


def test_pack_hunter_and_brute_targets() -> None:
    party = [fighter("weak", hp=5), fighter("strong", might=6)]
    e = engine(
        party,
        [fighter("hunter", ai="pack_hunter"), fighter("brute", ai="brute")],
        dice=FixedDice([99]),
    )
    hunter, brute = e.state.by_id("hunter#1"), e.state.by_id("brute#1")
    assert choose_action(e, hunter) == AttackAction("weak")
    assert choose_action(e, brute) == AttackAction("strong")


def test_policy_prefers_weakness() -> None:
    e = engine(
        [fighter("mage", abilities=("firebolt",))],
        [fighter("wolf", affinities={"fire": "weak"})],
        dice=FixedDice([1]),
    )
    assert choose_action(e, e.state.combatants[0]) == AbilityAction("firebolt", ("wolf#1",))


def test_caster_always_uses_damaging_ability() -> None:
    e = engine(
        [fighter("hero")],
        [fighter("witch", ai="caster", abilities=("firebolt",))],
        dice=FixedDice([1]),
    )
    assert choose_action(e, e.state.by_id("witch#1")) == AbilityAction("firebolt", ("hero",))


def test_default_style_attacks_when_the_coin_says_so() -> None:
    e = engine([fighter("hero")], [fighter("wolf", abilities=("firebolt",))])
    e.dice = FixedDice([1, 99])  # target pick, then the 50% ability roll (after initiative)
    assert choose_action(e, e.state.by_id("wolf#1")) == AttackAction("hero")
