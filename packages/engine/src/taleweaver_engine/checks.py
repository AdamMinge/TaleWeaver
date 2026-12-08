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
    dropped: int | None = None  # a lucky roll's other die


def _d20(dice: Dice, label: str, lucky: bool) -> tuple[int, int | None]:
    """One d20, or with luck two, keeping the better: (kept, dropped or None)."""
    first = dice.d20(label)
    if not lucky:
        return first, None
    second = dice.d20(f"{label} luck".strip())
    return max(first, second), min(first, second)


def resolve_check(  # noqa: PLR0913 - the test, and whether luck is spent on it
    dice: Dice, attribute: int, skill_rank: int, dc: int, label: str = "", *, lucky: bool = False
) -> CheckResult:
    natural, dropped = _d20(dice, label, lucky)
    total = natural + attribute + skill_rank
    outcome = classify(natural, total, dc)
    return CheckResult(natural, attribute, skill_rank, total, int(dc), outcome, dropped)


@dataclass(frozen=True)
class OpposedResult:
    attacker_total: int
    defender_total: int
    attacker_wins: bool
    attacker_natural: int = 0
    defender_natural: int = 0
    attacker_dropped: int | None = None  # a lucky attacker's other die


def resolve_opposed(
    dice: Dice,
    attacker: tuple[int, int],
    defender: tuple[int, int],
    label: str = "",
    *,
    lucky: bool = False,
) -> OpposedResult:
    """Each side rolls d20 + attribute + rank; the attacker wins only when strictly higher.
    A lucky attacker rolls two dice and keeps the better."""
    a_natural, dropped = _d20(dice, f"{label} attacker".strip(), lucky)
    d_natural = dice.d20(f"{label} defender".strip())
    a_total, d_total = a_natural + sum(attacker), d_natural + sum(defender)
    return OpposedResult(a_total, d_total, a_total > d_total, a_natural, d_natural, dropped)
