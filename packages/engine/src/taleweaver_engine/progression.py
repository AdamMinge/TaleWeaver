"""XP, levelling and spending progression points. Pure: every change returns a new sheet."""

from .character import CharacterSheet
from .content import Ability, Archetype, Skill
from .registry import Registry
from .stats import Attribute

XP_PER_ENEMY_LEVEL = 25
MAX_ATTRIBUTE = 10
MAX_SKILL_RANK = 5
XP_PER_LEVEL = 100
ATTRIBUTE_POINTS_PER_LEVEL = 2
SKILL_POINTS_PER_LEVEL = 2
ABILITY_PICKS_PER_LEVEL = 1


class ProgressionError(Exception):
    """A point can't be spent; the message says why, for the player."""


def xp_to_next(level: int) -> int:
    return XP_PER_LEVEL * level


def add_xp(sheet: CharacterSheet, amount: int) -> tuple[CharacterSheet, int]:
    """The sheet with `amount` XP added, and how many levels it gained."""
    level, xp, gained = sheet.level, sheet.xp + amount, 0
    while xp >= xp_to_next(level):
        xp -= xp_to_next(level)
        level += 1
        gained += 1
    return (
        sheet.model_copy(
            update={
                "level": level,
                "xp": xp,
                "attribute_points": sheet.attribute_points + ATTRIBUTE_POINTS_PER_LEVEL * gained,
                "skill_points": sheet.skill_points + SKILL_POINTS_PER_LEVEL * gained,
                "ability_picks": sheet.ability_picks + ABILITY_PICKS_PER_LEVEL * gained,
            }
        ),
        gained,
    )


def spend_attribute_point(sheet: CharacterSheet, attr: Attribute | str) -> CharacterSheet:
    if attr not in set(Attribute):
        raise ProgressionError(f"unknown attribute: {attr!r}")
    attr = Attribute(attr)
    if sheet.attribute_points < 1:
        raise ProgressionError("no attribute points left")
    current = sheet.attributes.get(attr)
    if current >= MAX_ATTRIBUTE:
        raise ProgressionError(f"{attr.value} is already at {MAX_ATTRIBUTE}")
    return sheet.model_copy(
        update={
            "attributes": sheet.attributes.model_copy(update={attr.value: current + 1}),
            "attribute_points": sheet.attribute_points - 1,
        }
    )


def spend_skill_point(sheet: CharacterSheet, skill_id: str, registry: Registry) -> CharacterSheet:
    if registry.find(Skill, skill_id) is None:
        raise ProgressionError(f"unknown skill: {skill_id!r}")
    if sheet.skill_points < 1:
        raise ProgressionError("no skill points left")
    rank = sheet.skills.get(skill_id, 0)
    if rank >= MAX_SKILL_RANK:
        raise ProgressionError(f"{skill_id} is already at rank {MAX_SKILL_RANK}")
    return sheet.model_copy(
        update={
            "skills": {**sheet.skills, skill_id: rank + 1},
            "skill_points": sheet.skill_points - 1,
        }
    )


def learnable(sheet: CharacterSheet, registry: Registry) -> list[str]:
    """Abilities the sheet could learn now: its class's list up to its level (in level
    order), then those it was taught; not learned yet, known content, not above its level."""
    candidates: list[str] = []
    archetype = registry.find(Archetype, sheet.archetype) if sheet.archetype else None
    if archetype is not None:
        for level in sorted(archetype.progression):
            if level <= sheet.level:
                candidates += archetype.progression[level]
    candidates += sheet.known_abilities
    result: list[str] = []
    for ability_id in dict.fromkeys(candidates):
        ability = registry.find(Ability, ability_id)
        if ability_id in sheet.abilities or ability is None or ability.level > sheet.level:
            continue
        result.append(ability_id)
    return result


def learn_ability(sheet: CharacterSheet, ability_id: str, registry: Registry) -> CharacterSheet:
    if sheet.ability_picks < 1:
        raise ProgressionError("no ability picks left")
    if ability_id in sheet.abilities:
        raise ProgressionError(f"{ability_id!r} is already learned")
    ability = registry.find(Ability, ability_id)
    if ability is not None and ability.level > sheet.level:
        raise ProgressionError(f"{ability_id!r} requires a higher level")
    if ability_id not in learnable(sheet, registry):
        raise ProgressionError(f"{ability_id!r} is not a known ability")
    return sheet.model_copy(
        update={
            "abilities": (*sheet.abilities, ability_id),
            "ability_picks": sheet.ability_picks - 1,
        }
    )
