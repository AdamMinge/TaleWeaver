from combat_helpers import FixedDice, combatant, fighter
from engine_helpers import make_registry
from taleweaver_engine.combat.resolve import apply_damage, compute_damage, roll_hit
from taleweaver_engine.content import Affinity, Source
from taleweaver_engine.stats import Attribute

REG = make_registry()
SLASH = REG.get(Source, "slash")
FIRE = REG.get(Source, "fire")


def pair(**target_fields: object):  # type: ignore[no-untyped-def]
    attacker = combatant(fighter("att", agility=2, spirit=3), "party", REG)
    target = combatant(fighter("tgt", might=4, spirit=2, **target_fields), "enemy", REG)
    return attacker, target


def test_roll_hit_natural_one_and_twenty() -> None:
    a, t = pair()
    assert not roll_hit(FixedDice([1]), a, t, magical=False).hit
    twenty = roll_hit(FixedDice([20]), a, t, magical=False)
    assert twenty.hit and twenty.crit
    # evasion 7 (agility 1): d20 4 + agility 2 = 6 misses, + spirit 3 = 7 hits
    assert not roll_hit(FixedDice([4]), a, t, magical=False).hit
    assert roll_hit(FixedDice([4]), a, t, magical=True).hit


def damage(source: Source, power: int, crit: bool = False, **target_fields: object) -> int:
    a, t = pair(**target_fields)
    return compute_damage(
        FixedDice([1]),
        a,
        t,
        power=power,
        source=source,
        scales_with=None,
        ignore_defense=False,
        crit=crit,
    ).amount


def test_physical_vs_magical_mitigation() -> None:
    assert damage(SLASH, 10) == 8  # defense 2
    assert damage(FIRE, 10) == 9  # resistance 1


def test_minimum_one_damage() -> None:
    assert damage(SLASH, 0) == 1


def test_affinity_multipliers_and_crit() -> None:
    assert damage(FIRE, 10, affinities={"fire": Affinity.WEAK}) == 14  # 13.5 rounds up
    assert damage(FIRE, 10, crit=True, affinities={"fire": Affinity.WEAK}) == 20  # 20.25
    assert damage(FIRE, 10, affinities={"fire": Affinity.RESIST}) == 5  # 4.5
    assert damage(FIRE, 10, affinities={"fire": Affinity.IMMUNE}) == 0


def test_scaling_adds_twice_the_attribute_unless_from_status() -> None:
    a, t = pair()
    kw = {"power": 10, "source": FIRE, "ignore_defense": True}
    spirit = Attribute.SPIRIT
    scaled = compute_damage(FixedDice([1]), a, t, scales_with=spirit, **kw)  # type: ignore[arg-type]
    unscaled = compute_damage(FixedDice([1]), a, t, scales_with=spirit, from_status=True, **kw)  # type: ignore[arg-type]
    assert (scaled.amount, unscaled.amount) == (16, 10)


def test_shield_soaks_first() -> None:
    a, t = pair()
    t.shield = 5
    hp = t.hp
    result = apply_damage(
        t,
        compute_damage(
            FixedDice([1]), a, t, power=8, source=SLASH, scales_with=None, ignore_defense=True
        ),
    )
    assert (t.shield, t.hp, result.shielded) == (0, hp - 3, 5)
