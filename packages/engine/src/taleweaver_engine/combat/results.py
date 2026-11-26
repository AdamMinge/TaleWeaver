"""The outcome of a finished fight: XP, loot, coin, and the party's new sheets."""

from collections.abc import Mapping
from dataclasses import dataclass

from ..character import CharacterSheet
from ..content import Creature
from ..dice import Dice
from ..economy.prices import coin_drop
from ..progression import XP_PER_ENEMY_LEVEL
from ..registry import Registry
from .state import CombatOutcome, CombatState


@dataclass(frozen=True)
class CombatResult:
    outcome: CombatOutcome
    xp: int
    loot: tuple[str, ...]
    coins: int
    party: tuple[CharacterSheet, ...]
    inventory: Mapping[str, int]
    known_affinities: frozenset[tuple[str, str]]
    turns: int


def build_result(state: CombatState, registry: Registry, dice: Dice) -> CombatResult:
    """Tally a finished fight. Rolls loot, then coin, on victory: call it once per fight."""
    if state.outcome is None:
        raise RuntimeError("combat is not over")
    xp = coins = 0
    loot: list[str] = []
    if state.outcome == "victory":
        enemies = [c for c in state.combatants if c.side == "enemy"]
        creatures: list[Creature] = []
        for c in enemies:
            xp += XP_PER_ENEMY_LEVEL * c.sheet.level
            creature = registry.find(Creature, c.sheet.creature_id) if c.sheet.creature_id else None
            if creature is None:
                continue
            creatures.append(creature)
            for entry in creature.loot:
                if dice.percent(entry.chance, "loot"):
                    loot.append(entry.item)
        # Coin is new in TaleWeaver: rolled after all loot so the loot rolls stay InfinityRoll's.
        coins = sum(coin_drop(creature, dice) for creature in creatures)
    party = tuple(
        c.sheet.model_copy(update={"hp": c.hp, "mp": c.mp})
        for c in state.combatants
        if c.side == "party"
    )
    return CombatResult(
        outcome=state.outcome,
        xp=xp,
        loot=tuple(loot),
        coins=coins,
        party=party,
        inventory=dict(state.inventory),
        known_affinities=frozenset(state.known_affinities),
        turns=state.turns,
    )
