"""Character sheets: heroes, companions and creatures share one immutable model.

Functions here never mutate a sheet; changes elsewhere return `sheet.model_copy(update=...)`.
"""

from collections import Counter
from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field

from .content import Affinity, AiStyle, Archetype, Attack, Creature, Item, Slot
from .registry import Registry
from .stats import Attribute, Attributes, DerivedStats, derive


class CharacterSheet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    level: int = Field(default=1, ge=1)
    xp: int = 0
    attributes: Attributes
    skills: Mapping[str, int] = {}
    abilities: tuple[str, ...] = ()
    known_abilities: tuple[str, ...] = ()  # taught or class-given; learnable with a pick
    equipment: Mapping[Slot, str] = {}
    affinities: Mapping[str, Affinity] = {}
    attack: Attack | None = None  # a natural attack (creatures)
    ai: AiStyle = AiStyle.DEFAULT
    creature_id: str | None = None
    hp: int | None = None  # None means full
    mp: int | None = None  # None means full
    attribute_points: int = 0
    skill_points: int = 0
    ability_picks: int = 0
    archetype: str | None = None


def from_archetype(archetype: Archetype, character_id: str, name: str) -> CharacterSheet:
    return CharacterSheet(
        id=character_id,
        name=name,
        attributes=archetype.attributes,
        skills=dict(archetype.skills),
        abilities=archetype.abilities,
        known_abilities=archetype.abilities,
        equipment=dict(archetype.equipment),
        archetype=archetype.id,
    )


def from_creature(creature: Creature, character_id: str, name: str | None = None) -> CharacterSheet:
    return CharacterSheet(
        id=character_id,
        name=name or creature.name,
        level=creature.level,
        attributes=creature.attributes,
        abilities=creature.abilities,
        affinities=dict(creature.affinities),
        attack=creature.attack,
        ai=creature.ai,
        creature_id=creature.id,
    )


def equipment_modifiers(sheet: CharacterSheet, registry: Registry) -> dict[str, int]:
    """Worn items' modifiers summed; gear the content no longer has adds nothing."""
    total: dict[str, int] = {}
    for item_id in sheet.equipment.values():
        item = registry.find(Item, item_id)
        for key, value in (item.modifiers if item else {}).items():
            total[key] = total.get(key, 0) + value
    return total


def sheet_stats(sheet: CharacterSheet, registry: Registry) -> DerivedStats:
    return derive(sheet.attributes, sheet.level, equipment_modifiers(sheet, registry))


def effective_attribute(
    sheet: CharacterSheet, attr: Attribute, modifiers: Mapping[str, int]
) -> int:
    """The attribute with its modifiers; never below 0."""
    return max(0, sheet.attributes.get(attr) + modifiers.get(attr.value, 0))


def current_hp_mp(sheet: CharacterSheet, stats: DerivedStats) -> tuple[int, int]:
    hp = stats.max_hp if sheet.hp is None else sheet.hp
    mp = stats.max_mp if sheet.mp is None else sheet.mp
    return hp, mp


def weapon_attack(sheet: CharacterSheet, registry: Registry) -> Attack | None:
    """The main-hand weapon's attack, else the sheet's natural attack, else None."""
    weapon = registry.find(Item, sheet.equipment.get(Slot.MAIN_HAND, ""))
    if weapon is not None and weapon.attack is not None:
        return weapon.attack
    return sheet.attack


def starting_inventory(archetypes: Iterable[Archetype]) -> dict[str, int]:
    """The items the classes start with, counted, in first-seen order."""
    return dict(Counter(item for archetype in archetypes for item in archetype.inventory))
