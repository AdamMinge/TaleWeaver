"""The mutable state of one fight, and the events it emits."""

from dataclasses import dataclass, field
from typing import Any, Literal

from .combatant import Combatant

CombatOutcome = Literal["victory", "defeat", "fled"]


@dataclass(frozen=True, slots=True)
class CombatEvent:
    kind: str
    text: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class CombatState:
    combatants: list[Combatant]
    now: int = 0
    log: list[CombatEvent] = field(default_factory=list)
    inventory: dict[str, int] = field(default_factory=dict)
    can_flee: bool = True
    outcome: CombatOutcome | None = None
    known_affinities: set[tuple[str, str]] = field(default_factory=set)
    turns: int = 0

    def by_id(self, id: str) -> Combatant:
        for c in self.combatants:
            if c.id == id:
                return c
        raise KeyError(id)

    def allies_of(self, c: Combatant, alive: bool = True) -> list[Combatant]:
        return [o for o in self.combatants if o.side == c.side and (o.alive or not alive)]

    def opponents_of(self, c: Combatant, alive: bool = True) -> list[Combatant]:
        return [o for o in self.combatants if o.side != c.side and (o.alive or not alive)]

    def emit(self, kind: str, text: str, **data: Any) -> None:
        self.log.append(CombatEvent(kind, text, data))
