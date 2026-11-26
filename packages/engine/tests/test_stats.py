from taleweaver_engine.stats import Attributes, DerivedStats, derive, heal_amount, scaling_bonus

SOLDIER = Attributes(might=4, agility=3, wits=1, spirit=2, presence=2)


def test_derive_level_one() -> None:
    assert derive(SOLDIER, 1) == DerivedStats(
        max_hp=44, max_mp=14, defense=2, resistance=1, evasion=9, speed=16, damage_taken_pct=0
    )


def test_level_raises_hp_and_mp() -> None:
    s = derive(SOLDIER, 3)
    assert (s.max_hp, s.max_mp) == (52, 18)


def test_modifiers_and_floors() -> None:
    s = derive(SOLDIER, 1, {"agility": -9, "speed": -50, "damage_taken_pct": -10})
    assert (s.evasion, s.speed, s.damage_taken_pct) == (6, 1, -10)


def test_heal_amount_and_scaling() -> None:
    assert scaling_bonus(3) == 6
    assert heal_amount(10, 3) == 16
    assert heal_amount(10, None) == 10
