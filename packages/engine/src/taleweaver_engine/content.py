"""Content models: sources, skills, statuses, abilities, items, creatures, archetypes.

A new content kind is one model here plus one `CONTENT_KINDS` row.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .effects import Effect
from .stats import MODIFIER_KEYS, Attribute, Attributes


class Targeting(StrEnum):
    SELF = "self"
    ONE_ENEMY = "one_enemy"
    ALL_ENEMIES = "all_enemies"
    ONE_ALLY = "one_ally"
    ALL_ALLIES = "all_allies"
    RANDOM_ENEMY = "random_enemy"


class Slot(StrEnum):
    MAIN_HAND = "main_hand"
    OFF_HAND = "off_hand"
    ARMOR = "armor"
    ACCESSORY = "accessory"
    CONSUMABLE = "consumable"
    MISC = "misc"


class Affinity(StrEnum):
    WEAK = "weak"
    NORMAL = "normal"
    RESIST = "resist"
    IMMUNE = "immune"
    ABSORB = "absorb"


class DamageCategory(StrEnum):
    PHYSICAL = "physical"
    MAGICAL = "magical"


class AiStyle(StrEnum):
    DEFAULT = "default"
    PACK_HUNTER = "pack_hunter"  # goes for the weakest target
    BRUTE = "brute"  # goes for the strongest target
    CASTER = "caster"  # always uses a damaging ability when it can


Stacking = Literal["refresh", "stack_duration", "intensity"]
TickTiming = Literal["turn_start", "turn_end", "none"]
TriggerEvent = Literal["on_hit", "on_struck", "turn_start", "turn_end"]

# Delays below this would let an actor take near-free extra turns; faster than the
# standard 100 costs points in the budget instead.
MIN_DELAY = 50


def _check_modifiers(v: Mapping[str, int]) -> Mapping[str, int]:
    bad = set(v) - MODIFIER_KEYS
    if bad:
        raise ValueError(f"unknown modifier keys: {sorted(bad)}")
    return v


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Named(_Model):
    id: str
    name: str = ""

    @model_validator(mode="before")
    @classmethod
    def _default_name(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and not data.get("name") and isinstance(data.get("id"), str):
            return {**data, "name": data["id"].replace("_", " ").title()}
        return data


class Source(_Named):
    kind: Literal["source"] = "source"
    category: DamageCategory


class Skill(_Named):
    kind: Literal["skill"] = "skill"
    attribute: Attribute


class Status(_Named):
    kind: Literal["status"] = "status"
    negative: bool = True
    stacking: Stacking = "refresh"
    max_stacks: int = Field(default=1, ge=1)
    duration: int = Field(default=1, ge=1)
    tick: TickTiming = "none"
    effects: tuple[Effect, ...] = ()
    modifiers: Mapping[str, int] = {}
    skip_turn: bool = False

    _mods = field_validator("modifiers")(classmethod(lambda cls, v: _check_modifiers(v)))


class Cost(_Model):
    mp: int = Field(default=0, ge=0)
    hp: int = Field(default=0, ge=0)
    delay: int = Field(default=100, ge=MIN_DELAY)
    cooldown: int = Field(default=0, ge=0)


class Ability(_Named):
    kind: Literal["ability"] = "ability"
    level: int = Field(default=1, ge=1)
    description: str = ""
    cost: Cost = Cost()
    target: Targeting
    effects: tuple[Effect, ...] = Field(min_length=1)


class Attack(_Model):
    source: str
    power: int = Field(ge=0)
    scales_with: Attribute | None = Attribute.MIGHT


class Trigger(_Model):
    event: TriggerEvent
    effect: Effect

    @model_validator(mode="before")
    @classmethod
    def _from_yaml(cls, v: Any) -> Any:
        """Accept the shorthand `{on_hit: {damage: ...}}`."""
        if isinstance(v, Mapping) and "event" not in v and len(v) == 1:
            ((event, effect),) = v.items()
            return {"event": event, "effect": effect}
        return v


class UseSpec(_Model):
    target: Targeting
    effects: tuple[Effect, ...]
    delay: int = Field(default=80, ge=MIN_DELAY)


class Item(_Named):
    kind: Literal["item"] = "item"
    level: int = Field(default=1, ge=1)
    slot: Slot
    attack: Attack | None = None
    modifiers: Mapping[str, int] = {}
    triggers: tuple[Trigger, ...] = ()
    grants: tuple[str, ...] = ()
    use: UseSpec | None = None
    value: int | None = Field(default=None, ge=0)  # price in coin

    _mods = field_validator("modifiers")(classmethod(lambda cls, v: _check_modifiers(v)))

    @model_validator(mode="after")
    def _use_iff_consumable(self) -> "Item":
        if (self.slot == Slot.CONSUMABLE) != (self.use is not None):
            raise ValueError("`use` is required exactly when slot is consumable")
        return self


class LootEntry(_Model):
    item: str
    chance: int = Field(ge=1, le=100)


class Creature(_Named):
    kind: Literal["creature"] = "creature"
    level: int = Field(ge=1)
    description: str = ""
    attributes: Attributes
    affinities: Mapping[str, Affinity] = {}
    abilities: tuple[str, ...] = ()
    attack: Attack | None = None
    ai: AiStyle = AiStyle.DEFAULT
    loot: tuple[LootEntry, ...] = ()
    coins: tuple[int, int] | None = None  # coin dropped (min, max); None: by level

    @field_validator("ai", mode="before")
    @classmethod
    def _ai_shapes(cls, v: Any) -> Any:
        """Accept both `ai: brute` and `ai: {style: brute}`."""
        if isinstance(v, Mapping):
            return v.get("style", AiStyle.DEFAULT)
        return v

    @field_validator("coins")
    @classmethod
    def _coin_range(cls, v: tuple[int, int] | None) -> tuple[int, int] | None:
        if v is not None and not 0 <= v[0] <= v[1]:
            raise ValueError("coins must be [min, max] with 0 <= min <= max")
        return v


class Archetype(_Named):
    kind: Literal["archetype"] = "archetype"
    attributes: Attributes
    skills: Mapping[str, Annotated[int, Field(ge=0, le=5)]] = {}
    abilities: tuple[str, ...] = ()
    equipment: Mapping[Slot, str] = {}
    inventory: tuple[str, ...] = ()
    # Level → abilities that become learnable at that level (the class's ability list).
    progression: Mapping[Annotated[int, Field(ge=2, le=20)], tuple[str, ...]] = {}


ContentEntry = Source | Skill | Status | Ability | Item | Creature | Archetype

CONTENT_KINDS: dict[str, type[ContentEntry]] = {
    "source": Source,
    "skill": Skill,
    "status": Status,
    "ability": Ability,
    "item": Item,
    "creature": Creature,
    "archetype": Archetype,
}


def parse_entry(data: Mapping[str, Any]) -> ContentEntry:
    kind = data.get("kind")
    cls = CONTENT_KINDS.get(kind) if isinstance(kind, str) else None
    if cls is None:
        raise ValueError(f"unknown content kind {kind!r}")
    return cls.model_validate(data)
