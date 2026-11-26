"""d20 tests: outcome bands, single checks and opposed checks."""

from dataclasses import dataclass
from enum import IntEnum, StrEnum

from .dice import Dice

NATURAL_FAIL = 1
NATURAL_CRIT = 20
CRIT_MARGIN = 10
PARTIAL_MARGIN = 3


class DCTier(IntEnum):
    EASY = 8
    MODERATE = 12
    HARD = 16
    VERY_HARD = 20
    HEROIC = 24


class Outcome(StrEnum):
    CRITICAL = "critical"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAIL = "fail"


def classify(natural: int, total: int, dc: int) -> Outcome:
    if natural == NATURAL_FAIL:
        return Outcome.FAIL
    if natural == NATURAL_CRIT or total >= dc + CRIT_MARGIN:
        return Outcome.CRITICAL
    if total >= dc:
        return Outcome.SUCCESS
    if total >= dc - PARTIAL_MARGIN:
        return Outcome.PARTIAL
    return Outcome.FAIL


@dataclass(frozen=True)
class CheckResult:
    natural: int
    attribute: int
    skill_rank: int
    total: int
    dc: int
    outcome: Outcome


def resolve_check(
    dice: Dice, attribute: int, skill_rank: int, dc: int, label: str = ""
) -> CheckResult:
    natural = dice.d20(label)
    total = natural + attribute + skill_rank
    return CheckResult(natural, attribute, skill_rank, total, int(dc), classify(natural, total, dc))


@dataclass(frozen=True)
class OpposedResult:
    attacker_total: int
    defender_total: int
    attacker_wins: bool


def resolve_opposed(
    dice: Dice, attacker: tuple[int, int], defender: tuple[int, int], label: str = ""
) -> OpposedResult:
    """Each side rolls d20 + attribute + rank; the attacker wins only when strictly higher."""
    a_total = dice.d20(f"{label} attacker".strip()) + sum(attacker)
    d_total = dice.d20(f"{label} defender".strip()) + sum(defender)
    return OpposedResult(a_total, d_total, a_total > d_total)
