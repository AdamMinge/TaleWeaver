"""Status bookkeeping in a fight: applying, removing and expiring."""

from ..content import Status
from ..effects import ALL_NEGATIVE
from .combatant import ActiveStatus, Combatant
from .state import CombatState


def add_status(state: CombatState, target: Combatant, status: Status, duration: int) -> None:
    existing = next((a for a in target.statuses if a.status.id == status.id), None)
    if existing is None:
        target.statuses.append(ActiveStatus(status, duration))
    elif status.stacking == "refresh":
        existing.duration = max(existing.duration, duration)
    elif status.stacking == "stack_duration":
        existing.duration += duration
    else:  # intensity
        existing.stacks = min(existing.stacks + 1, status.max_stacks)
        existing.duration = duration
    state.emit(
        "status_applied",
        f"{target.name} is afflicted with {status.name}."
        if status.negative
        else f"{target.name} gains {status.name}.",
        target=target.id,
        status=status.id,
    )


def remove_statuses(state: CombatState, target: Combatant, status_id: str) -> None:
    def doomed(a: ActiveStatus) -> bool:
        return a.status.negative if status_id == ALL_NEGATIVE else a.status.id == status_id

    target.statuses = [a for a in target.statuses if not doomed(a)]


def decrement_statuses(state: CombatState, c: Combatant) -> None:
    kept: list[ActiveStatus] = []
    for active in c.statuses:
        active.duration -= 1
        if active.duration <= 0:
            state.emit(
                "status_expired",
                f"{active.status.name} wears off {c.name}.",
                target=c.id,
                status=active.status.id,
            )
        else:
            kept.append(active)
    c.statuses = kept
    if c.shield_turns > 0:
        c.shield_turns -= 1
        if c.shield_turns == 0:
            c.shield = 0


def has_skip_turn(c: Combatant) -> bool:
    return any(a.status.skip_turn for a in c.statuses)
