"""Timeline combat: the one place in the engine with mutable runtime state (per fight)."""

from .actions import (
    AbilityAction,
    Action,
    AttackAction,
    DefendAction,
    FleeAction,
    IllegalActionError,
    ItemAction,
)
from .combatant import Combatant
from .engine import CombatEngine
from .policy import choose_action
from .results import CombatResult
from .runner import MAX_TURNS, Chooser, foes_from_creatures, party_from_archetypes, run_combat
from .state import CombatEvent, CombatOutcome

__all__ = [
    "MAX_TURNS",
    "AbilityAction",
    "Action",
    "AttackAction",
    "Chooser",
    "CombatEngine",
    "CombatEvent",
    "CombatOutcome",
    "CombatResult",
    "Combatant",
    "DefendAction",
    "FleeAction",
    "IllegalActionError",
    "ItemAction",
    "choose_action",
    "foes_from_creatures",
    "party_from_archetypes",
    "run_combat",
]
