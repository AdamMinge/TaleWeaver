"""How dangerous a fight is for the party: simulate it, count the wins.

Both sides are played by the policy (bosses too, as an approximation), the party at its
current HP and MP with its inventory. Deterministic for a seed.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .character import CharacterSheet
from .combat import CombatEngine, choose_action, run_combat
from .combat.runner import MAX_TURNS
from .dice import Dice
from .registry import Registry

RUNS = 100
THRESHOLDS = ((0.9, "easy"), (0.6, "fair"), (0.3, "hard"))  # else deadly


@dataclass(frozen=True)
class Rating:
    label: str  # easy | fair | hard | deadly
    win_rate: float

    def __str__(self) -> str:
        return f"{self.label} ({round(self.win_rate * 100)}% win)"


def label_for(win_rate: float) -> str:
    return next((label for floor, label in THRESHOLDS if win_rate >= floor), "deadly")


def rate(  # noqa: PLR0913 - a fight's whole setup plus the sample size
    party: Sequence[CharacterSheet],
    enemies: Sequence[CharacterSheet],
    registry: Registry,
    inventory: Mapping[str, int],
    *,
    seed: int,
    runs: int = RUNS,
) -> Rating:
    """Simulate the fight `runs` times (run i on Dice(seed + i)); a timeout is a loss."""
    wins = 0
    for i in range(runs):
        engine = CombatEngine(
            registry,
            Dice(seed + i),
            list(party),
            list(enemies),
            inventory=inventory,
            party_controller="policy",
        )
        result = run_combat(engine, choose_action, max_turns=MAX_TURNS)
        wins += result is not None and result.outcome == "victory"
    win_rate = wins / runs
    return Rating(label_for(win_rate), win_rate)
