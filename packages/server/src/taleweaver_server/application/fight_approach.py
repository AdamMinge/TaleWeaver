"""Meeting a fight before it starts: fight, talk them down, or slip away.

The rules settle a try with one check, by whoever in the party is best at it, against a
difficulty set by how dangerous the fight looked. Its die comes from a seed the fight's own
dice give, so the try is the same however often the screen is opened, and the fight's
dice are untouched. A success avoids the fight; a near miss starts it as it would have;
a failure starts it with the foes first to strike. A boss is never talked down, and a fight
the party can't flee from can't be slipped away from either.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from taleweaver_engine.character import CharacterSheet, effective_attribute, equipment_modifiers
from taleweaver_engine.checks import NATURAL_CRIT, NATURAL_FAIL, DCTier, Outcome, resolve_check
from taleweaver_engine.content import Skill
from taleweaver_engine.dice import Dice
from taleweaver_engine.registry import Registry
from taleweaver_engine.stats import Attribute
from taleweaver_protocol import FightChoice, RollSide, RollView

if TYPE_CHECKING:
    from .fight import PendingFight

ApproachKind = Literal["fight", "talk", "sneak"]
SEEDS: Final = 1_000_000  # the try's seed is drawn from 1..this


@dataclass(frozen=True)
class _Test:
    attribute: Attribute
    skills: tuple[str, ...]  # the best of these the member has counts
    label: str


TESTS: Final[dict[ApproachKind, _Test]] = {
    "talk": _Test(Attribute.PRESENCE, ("persuade", "intimidate", "deceive"), "Talk them down"),
    "sneak": _Test(Attribute.AGILITY, ("stealth",), "Slip away"),
}
DC_BY_DANGER: Final = {
    "easy": DCTier.EASY,
    "fair": DCTier.MODERATE,
    "hard": DCTier.HARD,
    "deadly": DCTier.VERY_HARD,
}
AFTER: Final[dict[Outcome, str]] = {
    Outcome.PARTIAL: "They hesitate, then come on anyway.",
    Outcome.FAIL: "They aren't fooled, and strike first!",
}


def danger_dc(rating: str) -> int:
    """The difficulty of avoiding a fight rated `rating` ("hard (45% win)")."""
    return int(DC_BY_DANGER.get(rating.split(" ", 1)[0], DCTier.HARD))


@dataclass(frozen=True)
class Attempt:
    """Who tries, and what they add to the die."""

    sheet: CharacterSheet
    value: int  # the attribute, with gear
    rank: int  # the best skill's rank
    rows: list[tuple[str, int]]  # ("Presence", 3), ("Persuade", 1)

    @property
    def bonus(self) -> int:
        return self.value + self.rank


def best_at(kind: ApproachKind, party: tuple[CharacterSheet, ...], registry: Registry) -> Attempt:
    """The standing member with the highest bonus for `kind` (the first of equals)."""
    test = TESTS[kind]
    skills = [s for s in (registry.find(Skill, id) for id in test.skills) if s is not None]
    best: Attempt | None = None
    for sheet in party:
        if sheet.hp is not None and sheet.hp <= 0:
            continue
        value = effective_attribute(sheet, test.attribute, equipment_modifiers(sheet, registry))
        rows = [(test.attribute.value.title(), value)]
        top = max(skills, key=lambda s: sheet.skills.get(s.id, 0), default=None)
        rank = sheet.skills.get(top.id, 0) if top is not None else 0
        if top is not None and rank:
            rows.append((top.name, rank))
        tried = Attempt(sheet, value, rank, rows)
        if best is None or tried.bonus > best.bonus:
            best = tried
    if best is None:  # pragma: no cover - a fight never starts with no one standing
        raise ValueError("no one in the party can try")
    return best


def chance(bonus: int, dc: int) -> int:
    """The chance in percent that d20 + `bonus` succeeds against `dc` (a 1 always fails,
    a 20 always succeeds)."""
    wins = sum(
        1
        for natural in range(1, 21)
        if natural != NATURAL_FAIL and (natural == NATURAL_CRIT or natural + bonus >= dc)
    )
    return wins * 5


def options(fight: "PendingFight", registry: Registry) -> list[tuple[ApproachKind, Attempt | None]]:
    """What the party may do, in order: fight, then talk (no boss), then slip away (when
    the party could flee)."""
    found: list[tuple[ApproachKind, Attempt | None]] = [("fight", None)]
    if not fight.bosses:
        found.append(("talk", best_at("talk", fight.party, registry)))
    if fight.can_flee:
        found.append(("sneak", best_at("sneak", fight.party, registry)))
    return found


def choices(fight: "PendingFight", registry: Registry) -> list[FightChoice]:
    dc = danger_dc(fight.rating)
    out = []
    for index, (kind, attempt) in enumerate(options(fight, registry)):
        if attempt is None:
            out.append(
                FightChoice(
                    index=index,
                    label="Fight",
                    group="approach",
                    detail="Meet them head on",
                    action="approach:fight",
                    action_label="Fight",
                )
            )
            continue
        test = TESTS[kind]
        adds = " + ".join(f"{label} {n}" for label, n in attempt.rows)
        detail = f"{attempt.sheet.name} · {adds} vs DC {dc} · {chance(attempt.bonus, dc)}%"
        out.append(
            FightChoice(
                index=index,
                label=test.label,
                group="approach",
                detail=detail,
                action=f"approach:{kind}",
                action_label=test.label,
            )
        )
    return out


@dataclass(frozen=True)
class Tried:
    outcome: Outcome
    line: str  # "Mira — Persuade 14 vs 12: success"
    roll: RollView


def attempt(fight: "PendingFight", kind: ApproachKind, registry: Registry) -> Tried:
    """Roll the party's try at `kind` (talk or sneak) with the fight's own seed."""
    who = best_at(kind, fight.party, registry)
    test = TESTS[kind]
    dc = danger_dc(fight.rating)
    dice = Dice(Dice.restore(fight.dice).d(SEEDS, "approach"))
    r = resolve_check(dice, who.value, who.rank, dc, label=kind)
    tested = who.rows[-1][0]
    line = f"{who.sheet.name} — {tested} {r.total} vs {r.dc}: {r.outcome}"
    side = RollSide(name=who.sheet.name, natural=r.natural, bonuses=who.rows, total=r.total)
    reason = f"{test.label.lower()}: {', '.join(sheet.name for sheet in fight.foes)}"
    return Tried(
        r.outcome, line, RollView(sides=[side], dc=r.dc, outcome=str(r.outcome), reason=reason)
    )
