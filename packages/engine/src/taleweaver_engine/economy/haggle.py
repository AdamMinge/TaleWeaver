"""Haggling: one Persuade roll by the party's best talker moves a merchant's prices for the day."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from ..character import CharacterSheet
from ..checks import CheckResult, DCTier, Outcome, resolve_check
from ..content import Skill
from ..dice import Dice

HAGGLE_SKILL = "persuade"

# Percent added to the merchant's prices (selling moves the other way).
HAGGLE_PCT: dict[Outcome, int] = {
    Outcome.CRITICAL: -20,
    Outcome.SUCCESS: -10,
    Outcome.PARTIAL: 0,
    Outcome.FAIL: 10,
}


class Attitude(StrEnum):
    DEVOTED = "devoted"
    FRIENDLY = "friendly"
    NEUTRAL = "neutral"
    UNFRIENDLY = "unfriendly"
    HOSTILE = "hostile"


TIER_BY_ATTITUDE: dict[Attitude, DCTier] = {
    Attitude.DEVOTED: DCTier.EASY,
    Attitude.FRIENDLY: DCTier.EASY,
    Attitude.NEUTRAL: DCTier.MODERATE,
    Attitude.UNFRIENDLY: DCTier.HARD,
    Attitude.HOSTILE: DCTier.VERY_HARD,
}


@dataclass(frozen=True)
class HaggleResult:
    haggler_id: str
    check: CheckResult
    pct: int  # added to today's prices (negative: cheaper)


def haggle_bonus(sheet: CharacterSheet, skill: Skill) -> int:
    """The base attribute plus the skill rank, as a check adds them."""
    return sheet.attributes.get(skill.attribute) + sheet.skills.get(skill.id, 0)


def best_haggler(sheets: Sequence[CharacterSheet], skill: Skill) -> CharacterSheet | None:
    """Who does the talking: the best bonus; ties go to the first in party order."""
    best: CharacterSheet | None = None
    for sheet in sheets:
        if best is None or haggle_bonus(sheet, skill) > haggle_bonus(best, skill):
            best = sheet
    return best


def haggle(
    sheets: Sequence[CharacterSheet], skill: Skill, attitude: Attitude, dice: Dice
) -> HaggleResult:
    talker = best_haggler(sheets, skill)
    if talker is None:
        raise ValueError("nobody to haggle")
    check = resolve_check(
        dice,
        talker.attributes.get(skill.attribute),
        talker.skills.get(skill.id, 0),
        TIER_BY_ATTITUDE[attitude],
        "haggle",
    )
    return HaggleResult(talker.id, check, HAGGLE_PCT[check.outcome])
