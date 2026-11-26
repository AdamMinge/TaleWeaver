"""Seeded dice: the only module allowed to import `random`.

A game's dice are seeded and their state is saved with the game, so every roll and fight
can be replayed. `snapshot()` is JSON-safe for the database.
"""

import random
from dataclasses import dataclass
from typing import Any

DiceSnapshot = dict[str, Any]


@dataclass(frozen=True)
class RollRecord:
    label: str
    sides: int
    result: int


class Dice:
    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self.history: list[RollRecord] = []

    def d(self, sides: int, label: str = "") -> int:
        result = self._rng.randint(1, sides)
        self.history.append(RollRecord(label, sides, result))
        return result

    def d20(self, label: str = "") -> int:
        return self.d(20, label)

    def percent(self, chance: int, label: str = "") -> bool:
        """True with `chance`% probability; always rolls one d100 so sequences stay stable."""
        return self.d(100, label) <= chance

    def variance(self, value: float, pct: int = 10) -> float:
        spread = pct / 100
        return value * self._rng.uniform(1 - spread, 1 + spread)

    def snapshot(self) -> DiceSnapshot:
        version, internal, gauss = self._rng.getstate()
        return {"version": version, "internal": list(internal), "gauss": gauss}

    @classmethod
    def restore(cls, snapshot: DiceSnapshot) -> "Dice":
        dice = cls()
        dice._rng.setstate((snapshot["version"], tuple(snapshot["internal"]), snapshot["gauss"]))
        return dice
