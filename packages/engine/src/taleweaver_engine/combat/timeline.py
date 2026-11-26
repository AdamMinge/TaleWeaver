"""The speed-based turn timeline: lower `next_turn_at` acts first."""

from collections.abc import Sequence

from ..dice import Dice
from .combatant import Combatant

STANDARD_DELAY = 100


def delay_ticks(delay: int, speed: int) -> int:
    return delay * 100 // max(speed, 1)


def initial_schedule(combatants: Sequence[Combatant], dice: Dice) -> None:
    for c in combatants:
        c.next_turn_at = delay_ticks(STANDARD_DELAY, c.stats().speed) + dice.d(20, "initiative")


def _key(turn_at: int, c: Combatant, index: int) -> tuple[int, int, int, int]:
    return (turn_at, -c.stats().speed, 0 if c.side == "party" else 1, index)


def order_key(c: Combatant, index: int) -> tuple[int, int, int, int]:
    return _key(c.next_turn_at, c, index)


def next_actor(combatants: Sequence[Combatant]) -> Combatant | None:
    living = [(order_key(c, i), c) for i, c in enumerate(combatants) if c.alive]
    return min(living, key=lambda kc: kc[0])[1] if living else None


def schedule_after_action(c: Combatant, now: int, delay: int) -> None:
    c.next_turn_at = now + delay_ticks(delay, c.stats().speed)


def push_back(c: Combatant, delay: int, now: int) -> None:
    c.next_turn_at = max(now, c.next_turn_at + delay_ticks(delay, c.stats().speed))


def preview(combatants: Sequence[Combatant], n: int) -> list[str]:
    """The next `n` actors' ids, assuming each takes a standard-delay action."""
    times = {i: c.next_turn_at for i, c in enumerate(combatants) if c.alive}
    out: list[str] = []
    for _ in range(n):
        if not times:
            break
        i = min(times, key=lambda j: _key(times[j], combatants[j], j))
        c = combatants[i]
        out.append(c.id)
        times[i] += delay_ticks(STANDARD_DELAY, c.stats().speed)
    return out
