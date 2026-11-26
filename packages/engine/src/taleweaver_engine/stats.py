"""Attributes and the stats derived from them."""

from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

MAX_ATTRIBUTE_VALUE = 10


class Attribute(StrEnum):
    MIGHT = "might"
    AGILITY = "agility"
    WITS = "wits"
    SPIRIT = "spirit"
    PRESENCE = "presence"


class Attributes(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    might: int = Field(default=1, ge=0, le=MAX_ATTRIBUTE_VALUE)
    agility: int = Field(default=1, ge=0, le=MAX_ATTRIBUTE_VALUE)
    wits: int = Field(default=1, ge=0, le=MAX_ATTRIBUTE_VALUE)
    spirit: int = Field(default=1, ge=0, le=MAX_ATTRIBUTE_VALUE)
    presence: int = Field(default=1, ge=0, le=MAX_ATTRIBUTE_VALUE)

    def get(self, attr: Attribute) -> int:
        value: int = getattr(self, attr.value)
        return value


class DerivedStats(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_hp: int
    max_mp: int
    defense: int
    resistance: int
    evasion: int
    speed: int
    damage_taken_pct: int


DERIVED_KEYS: frozenset[str] = frozenset(DerivedStats.model_fields)
MODIFIER_KEYS: frozenset[str] = frozenset(a.value for a in Attribute) | DERIVED_KEYS


def derive(
    attrs: Attributes, level: int, modifiers: Mapping[str, int] | None = None
) -> DerivedStats:
    mods = modifiers or {}

    def a(attr: Attribute) -> int:
        return max(0, attrs.get(attr) + mods.get(attr.value, 0))

    might, agility = a(Attribute.MIGHT), a(Attribute.AGILITY)
    wits, spirit = a(Attribute.WITS), a(Attribute.SPIRIT)
    base = {
        "max_hp": 20 + 5 * might + 4 * level,
        "max_mp": 5 + 3 * spirit + wits + 2 * level,
        "defense": might // 2,
        "resistance": spirit // 2,
        "evasion": 6 + agility,
        "speed": 10 + 2 * agility,
        "damage_taken_pct": 0,
    }
    out: dict[str, int] = {}
    for key, value in base.items():
        total = value + mods.get(key, 0)
        if key == "speed":
            total = max(1, total)
        elif key != "damage_taken_pct":
            total = max(0, total)
        out[key] = total
    return DerivedStats(**out)


def scaling_bonus(attribute: int) -> int:
    """What a scaling attribute adds to damage, heals and shields: twice its value."""
    return 2 * attribute


def heal_amount(power: int, attribute: int | None) -> int:
    """HP a heal restores: its power plus the scaling bonus, in fights and outside them."""
    return power + (scaling_bonus(attribute) if attribute is not None else 0)
