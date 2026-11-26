"""Automated fight simulation for balance testing."""

from collections.abc import Sequence
from dataclasses import dataclass

from .combat import CombatEngine, CombatResult, choose_action, run_combat
from .combat.runner import MAX_TURNS, foes_from_creatures, party_from_archetypes
from .dice import Dice
from .registry import Registry


@dataclass(frozen=True)
class SimReport:
    runs: int
    victories: int
    defeats: int
    fled: int
    timeouts: int
    avg_turns: float

    @property
    def victory_rate(self) -> float:
        return self.victories / self.runs


def run_auto_fight(
    registry: Registry,
    party: Sequence[str],
    enemies: Sequence[str],
    seed: int,
    max_turns: int = MAX_TURNS,
) -> CombatResult | None:
    """Archetypes vs creatures, both sides played by the policy, no consumables."""
    engine = CombatEngine(
        registry,
        Dice(seed),
        party_from_archetypes(registry, party),
        foes_from_creatures(registry, enemies),
        party_controller="policy",
    )
    return run_combat(engine, choose_action, max_turns=max_turns)


def simulate(
    registry: Registry, party: Sequence[str], enemies: Sequence[str], runs: int, seed: int
) -> SimReport:
    """`runs` auto fights; run i uses Dice(seed + i)."""
    counts = {"victory": 0, "defeat": 0, "fled": 0}
    timeouts = turns = 0
    for i in range(runs):
        result = run_auto_fight(registry, party, enemies, seed + i)
        if result is None:
            timeouts += 1
            continue
        counts[result.outcome] += 1
        turns += result.turns
    finished = runs - timeouts
    return SimReport(
        runs=runs,
        victories=counts["victory"],
        defeats=counts["defeat"],
        fled=counts["fled"],
        timeouts=timeouts,
        avg_turns=turns / finished if finished else 0.0,
    )
