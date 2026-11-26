"""A fighter in one fight: a sheet plus its runtime HP, MP, statuses and timeline slot.

The sheet is never mutated; the fight's changes live on the Combatant.
"""

from dataclasses import dataclass, field
from typing import Literal

from ..character import (
    CharacterSheet,
    current_hp_mp,
    effective_attribute,
    equipment_modifiers,
    sheet_stats,
    weapon_attack,
)
from ..content import Affinity, Attack, Status
from ..registry import Registry
from ..stats import Attribute, DerivedStats, derive

Side = Literal["party", "enemy"]
Controller = Literal["player", "policy"]

UNARMED = Attack(source="blunt", power=2, scales_with=Attribute.MIGHT)


def round_half_up(x: float) -> int:
    return int(x + 0.5)


@dataclass(slots=True)
class ActiveStatus:
    status: Status
    duration: int
    stacks: int = 1


@dataclass
class Combatant:
    id: str
    name: str
    side: Side
    sheet: CharacterSheet
    registry: Registry = field(repr=False)
    hp: int
    mp: int
    statuses: list[ActiveStatus] = field(default_factory=list)
    shield: int = 0
    shield_turns: int = 0
    next_turn_at: int = 0
    cooldowns: dict[str, int] = field(default_factory=dict)
    controller: Controller = "policy"

    @classmethod
    def from_sheet(
        cls, sheet: CharacterSheet, side: Side, registry: Registry, controller: Controller
    ) -> "Combatant":
        hp, mp = current_hp_mp(sheet, sheet_stats(sheet, registry))
        return cls(
            id=sheet.id,
            name=sheet.name,
            side=side,
            sheet=sheet,
            registry=registry,
            hp=hp,
            mp=mp,
            controller=controller,
        )

    def modifiers(self) -> dict[str, int]:
        total = equipment_modifiers(self.sheet, self.registry)
        for active in self.statuses:
            mult = active.stacks if active.status.stacking == "intensity" else 1
            for key, value in active.status.modifiers.items():
                total[key] = total.get(key, 0) + value * mult
        return total

    def stats(self) -> DerivedStats:
        return derive(self.sheet.attributes, self.sheet.level, self.modifiers())

    def attribute(self, attr: Attribute) -> int:
        return effective_attribute(self.sheet, attr, self.modifiers())

    @property
    def alive(self) -> bool:
        return self.hp > 0

    def affinity(self, source_id: str) -> Affinity:
        return self.sheet.affinities.get(source_id, Affinity.NORMAL)

    def weapon_attack(self) -> Attack:
        return weapon_attack(self.sheet, self.registry) or UNARMED

    def has_status(self, id: str) -> bool:
        return any(s.status.id == id for s in self.statuses)
