"""Wearing items and using them outside a fight. Pure: every change returns a new sheet."""

from collections.abc import Mapping
from dataclasses import dataclass

from .character import (
    CharacterSheet,
    current_hp_mp,
    effective_attribute,
    equipment_modifiers,
    sheet_stats,
    weapon_attack,
)
from .content import Item, Slot
from .effects import HealEffect, RestoreResourceEffect
from .registry import Registry
from .stats import Attribute, DerivedStats, heal_amount

WEARABLE = (Slot.MAIN_HAND, Slot.OFF_HAND, Slot.ARMOR, Slot.ACCESSORY)
OUTSIDE_COMBAT_EFFECTS = (HealEffect, RestoreResourceEffect)
NO_ATTACK = "—"


class EquipmentError(Exception):
    """An item can't be worn or used now; the message says why, for the player."""


@dataclass(frozen=True)
class StatChange:
    label: str
    before: str
    after: str


@dataclass(frozen=True)
class Equipped:
    sheet: CharacterSheet
    displaced: str | None  # the item id taken off, if any


@dataclass(frozen=True)
class Used:
    sheet: CharacterSheet
    hp_gained: int
    mp_gained: int
    text: str  # "+20 HP", "+5 MP" or "+20 HP, +5 MP"


def can_equip(sheet: CharacterSheet, item: Item) -> str | None:
    """None when the sheet may wear the item, else the reason."""
    if item.slot not in WEARABLE:
        return f"{item.name} can't be worn"
    if item.level > sheet.level:
        return f"needs level {item.level} ({sheet.name} is L{sheet.level})"
    return None


def keep_missing(
    before: DerivedStats, after: DerivedStats, hp: int | None, mp: int | None
) -> tuple[int | None, int | None]:
    """HP and MP with as much missing after a change of maxima as before (None stays None)."""
    new_hp = None if hp is None else after.max_hp - (before.max_hp - hp)
    new_mp = None if mp is None else after.max_mp - (before.max_mp - mp)
    return new_hp, new_mp


def _regear(
    sheet: CharacterSheet, equipment: Mapping[Slot, str], registry: Registry
) -> CharacterSheet:
    """The sheet wearing `equipment`, keeping HP and MP missing; refuses to knock it out."""
    trial = sheet.model_copy(update={"equipment": dict(equipment)})
    hp, mp = keep_missing(
        sheet_stats(sheet, registry), sheet_stats(trial, registry), sheet.hp, sheet.mp
    )
    if hp is not None and hp < 1:
        raise EquipmentError(f"{sheet.name} is too hurt for that change of gear")
    if mp is not None and mp < 0:
        raise EquipmentError(f"{sheet.name} is too drained of MP for that change of gear")
    return trial.model_copy(update={"hp": hp, "mp": mp})


def equip(sheet: CharacterSheet, item: Item, registry: Registry) -> Equipped:
    reason = can_equip(sheet, item)
    if reason is not None:
        raise EquipmentError(reason)
    displaced = sheet.equipment.get(item.slot)
    new = _regear(sheet, {**sheet.equipment, item.slot: item.id}, registry)
    return Equipped(new, displaced)


def unequip(sheet: CharacterSheet, slot: Slot, registry: Registry) -> Equipped:
    if slot not in sheet.equipment:
        return Equipped(sheet, None)
    remaining = {s: i for s, i in sheet.equipment.items() if s != slot}
    return Equipped(_regear(sheet, remaining, registry), sheet.equipment[slot])


def stat_numbers(sheet: CharacterSheet, registry: Registry) -> dict[str, str]:
    """What a sheet shows: derived stats, effective attributes and the attack."""
    stats = sheet_stats(sheet, registry).model_dump()
    numbers = {k.replace("_", " ").capitalize(): str(v) for k, v in stats.items()}
    mods = equipment_modifiers(sheet, registry)
    for attr in Attribute:
        numbers[attr.value.title()] = str(effective_attribute(sheet, attr, mods))
    attack = weapon_attack(sheet, registry)
    numbers["Attack"] = f"{attack.source} {attack.power}" if attack else NO_ATTACK
    return numbers


def _diff(before: CharacterSheet, after: CharacterSheet, registry: Registry) -> list[StatChange]:
    a, b = stat_numbers(before, registry), stat_numbers(after, registry)
    return [StatChange(k, a[k], b[k]) for k in a if a[k] != b[k]]


def preview(sheet: CharacterSheet, item: Item, registry: Registry) -> list[StatChange]:
    """What wearing the item would change (only what changes)."""
    trial = sheet.model_copy(update={"equipment": {**sheet.equipment, item.slot: item.id}})
    return _diff(sheet, trial, registry)


def preview_unequip(sheet: CharacterSheet, slot: Slot, registry: Registry) -> list[StatChange]:
    remaining = {s: i for s, i in sheet.equipment.items() if s != slot}
    return _diff(sheet, sheet.model_copy(update={"equipment": remaining}), registry)


def usable_outside_combat(item: Item) -> bool:
    """A consumable whose every effect works between fights (healing, restoring MP)."""
    return item.use is not None and all(
        isinstance(e, OUTSIDE_COMBAT_EFFECTS) for e in item.use.effects
    )


def use_outside_combat(sheet: CharacterSheet, item: Item, registry: Registry) -> Used:
    if item.use is None:
        raise EquipmentError(f"{item.name} can't be used")
    if not usable_outside_combat(item):
        raise EquipmentError(f"{item.name} can only be used in a fight")
    stats = sheet_stats(sheet, registry)
    mods = equipment_modifiers(sheet, registry)
    hp, mp = current_hp_mp(sheet, stats)
    gained_hp = gained_mp = 0
    for effect in item.use.effects:
        if isinstance(effect, HealEffect):
            attr = effect.scales_with
            value = None if attr is None else effective_attribute(sheet, attr, mods)
            new = min(stats.max_hp, hp + heal_amount(effect.power, value))
            gained_hp, hp = gained_hp + new - hp, new
        elif isinstance(effect, RestoreResourceEffect):
            new = min(stats.max_mp, mp + effect.amount)
            gained_mp, mp = gained_mp + new - mp, new
    if not gained_hp and not gained_mp:
        heals = any(isinstance(e, HealEffect) for e in item.use.effects)
        raise EquipmentError(f"{sheet.name} is already at full {'health' if heals else 'MP'}")
    new_sheet = sheet.model_copy(
        update={
            "hp": None if hp >= stats.max_hp else hp,
            "mp": None if mp >= stats.max_mp else mp,
        }
    )
    parts = [f"+{gained_hp} HP" if gained_hp else "", f"+{gained_mp} MP" if gained_mp else ""]
    return Used(new_sheet, gained_hp, gained_mp, ", ".join(p for p in parts if p))
