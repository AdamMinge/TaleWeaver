"""Spending levelling points as one staged plan: all of it, or none of it."""

from pydantic import BaseModel, ConfigDict, NonNegativeInt

from .character import CharacterSheet, sheet_stats
from .content import Ability, Skill
from .equipment import keep_missing
from .progression import (
    MAX_ATTRIBUTE,
    MAX_SKILL_RANK,
    ProgressionError,
    learn_ability,
    learnable,
    spend_attribute_point,
    spend_skill_point,
)
from .registry import Registry
from .stats import Attribute


class LevelPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    raises: dict[Attribute, NonNegativeInt] = {}  # attribute -> points
    ranks: dict[str, NonNegativeInt] = {}  # skill -> ranks
    learn: tuple[str, ...] = ()  # ability ids

    def is_empty(self) -> bool:
        return not (any(self.raises.values()) or any(self.ranks.values()) or self.learn)


def apply_plan(
    sheet: CharacterSheet, plan: LevelPlan, registry: Registry
) -> tuple[CharacterSheet, list[str]]:
    """The sheet after the whole plan, and what changed; ProgressionError if any step fails."""
    trial = sheet
    changes: list[str] = []
    for attr, n in plan.raises.items():
        old = trial.attributes.get(attr)
        for _ in range(n):
            trial = spend_attribute_point(trial, attr)
        if n:
            changes.append(f"{attr.value.title()} {old}→{trial.attributes.get(attr)}")
    for skill_id, n in plan.ranks.items():
        old = trial.skills.get(skill_id, 0)
        for _ in range(n):
            trial = spend_skill_point(trial, skill_id, registry)
        if n:
            name = registry.get(Skill, skill_id).name
            changes.append(f"{name} {old}→{trial.skills[skill_id]}")
    for ability_id in plan.learn:
        trial = learn_ability(trial, ability_id, registry)
        changes.append(f"learns {registry.get(Ability, ability_id).name}")
    # Keep the HP and MP missing, as with gear; clamped, so a raise never knocks anyone out.
    hp, mp = keep_missing(
        sheet_stats(sheet, registry), sheet_stats(trial, registry), trial.hp, trial.mp
    )
    trial = trial.model_copy(
        update={"hp": None if hp is None else max(1, hp), "mp": None if mp is None else max(0, mp)}
    )
    return trial, changes


def spendable(sheet: CharacterSheet, registry: Registry) -> int:
    """Points to spend; ability picks count only while something is learnable."""
    picks = sheet.ability_picks if learnable(sheet, registry) else 0
    return sheet.attribute_points + sheet.skill_points + picks


def _spread(points: int, order: list[str], values: dict[str, int], cap: int) -> dict[str, int]:
    """Points two at a time over the first two not-capped names in `order`."""
    added: dict[str, int] = {}
    values = dict(values)
    while points:
        open_names = [n for n in order if values[n] < cap][:2]
        if not open_names:
            break
        for name in open_names:
            if points:
                values[name] += 1
                added[name] = added.get(name, 0) + 1
                points -= 1
    return added


def auto_build(sheet: CharacterSheet, registry: Registry) -> CharacterSheet:
    """Spend a fresh sheet's points the way its class would (GM-made NPCs above level 1)."""
    attrs = sorted(Attribute, key=lambda a: -sheet.attributes.get(a))
    raises = _spread(
        sheet.attribute_points,
        [a.value for a in attrs],
        {a.value: sheet.attributes.get(a) for a in attrs},
        MAX_ATTRIBUTE,
    )
    attribute_raises = {Attribute(name): n for name, n in raises.items()}
    skills = sorted(
        registry.all_of(Skill),
        key=lambda s: (-sheet.skills.get(s.id, 0), -sheet.attributes.get(s.attribute), s.id),
    )
    ranks = _spread(
        sheet.skill_points,
        [s.id for s in skills],
        {s.id: sheet.skills.get(s.id, 0) for s in skills},
        MAX_SKILL_RANK,
    )
    learn = learnable(sheet, registry)[: sheet.ability_picks]
    try:
        built, _ = apply_plan(
            sheet, LevelPlan(raises=attribute_raises, ranks=ranks, learn=tuple(learn)), registry
        )
    except ProgressionError:  # never block creating an NPC
        return sheet
    return built
