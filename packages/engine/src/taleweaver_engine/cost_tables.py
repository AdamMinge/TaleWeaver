"""Cost tables: per-unit point prices and per-level budgets."""

from typing import Literal

from .content import Affinity, Targeting
from .stats import Attribute

MODIFIER_COST: dict[str, float] = {
    **{a.value: 2.0 for a in Attribute},
    "max_hp": 0.25,
    "max_mp": 0.3,
    "defense": 1.5,
    "resistance": 1.5,
    "evasion": 1.0,
    "speed": 1.0,
    "damage_taken_pct": 0.2,
}

TARGET_MULT: dict[Targeting, float] = {
    Targeting.SELF: 1.0,
    Targeting.ONE_ENEMY: 1.0,
    Targeting.ONE_ALLY: 1.0,
    Targeting.RANDOM_ENEMY: 0.8,
    Targeting.ALL_ENEMIES: 1.5,
    Targeting.ALL_ALLIES: 1.5,
}

AFFINITY_COST: dict[Affinity, float] = {
    Affinity.WEAK: -4.0,
    Affinity.NORMAL: 0.0,
    Affinity.RESIST: 4.0,
    Affinity.IMMUNE: 8.0,
    Affinity.ABSORB: 10.0,
}

BudgetedKind = Literal["ability", "item", "creature"]


def budget_for(kind: BudgetedKind, level: int) -> float:
    base, per_level = {"ability": (10, 4), "item": (6, 4), "creature": (20, 14)}[kind]
    return float(base + per_level * level)
