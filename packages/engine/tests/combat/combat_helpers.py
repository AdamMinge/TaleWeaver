"""Builders for combat tests."""

from collections.abc import Sequence
from typing import Any

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.combat.combatant import Combatant, Side
from taleweaver_engine.combat.state import CombatState
from taleweaver_engine.dice import Dice, RollRecord
from taleweaver_engine.registry import Registry
from taleweaver_engine.stats import Attributes


def fighter(id: str, level: int = 1, **fields: Any) -> CharacterSheet:
    """A sheet; attribute names among `fields` go to its Attributes."""
    attrs = {k: fields.pop(k) for k in list(fields) if k in Attributes.model_fields}
    return CharacterSheet(
        id=id, name=id.title(), level=level, attributes=Attributes(**attrs), **fields
    )


def combatant(sheet: CharacterSheet, side: Side, registry: Registry) -> Combatant:
    return Combatant.from_sheet(sheet, side, registry, "policy")


def state_of(*combatants: Combatant) -> CombatState:
    return CombatState(combatants=list(combatants))


class FixedDice(Dice):
    """d() returns the queued values in order, then repeats the last; variance is exact."""

    def __init__(self, values: Sequence[int]) -> None:
        super().__init__(0)
        self.values = list(values)

    def d(self, sides: int, label: str = "") -> int:
        value = self.values.pop(0) if len(self.values) > 1 else self.values[0]
        self.history.append(RollRecord(label, sides, value))
        return value

    def variance(self, value: float, pct: int = 10) -> float:
        return value
