"""The one fight loop: the game, the sim and the tests all run fights here."""

from collections.abc import Callable, Sequence

from ..character import CharacterSheet, from_archetype, from_creature
from ..content import Archetype, Creature
from ..registry import Registry
from .actions import Action
from .combatant import Combatant
from .engine import CombatEngine
from .results import CombatResult
from .state import CombatEvent

MAX_TURNS = 1000  # a fight that runs this long is stopped (a timeout)

Chooser = Callable[[CombatEngine, Combatant], Action]


def party_from_archetypes(registry: Registry, archetype_ids: Sequence[str]) -> list[CharacterSheet]:
    """Fresh heroes, one per archetype id; hero i of archetype a has id f"{a}_{i}"."""
    sheets = []
    for i, archetype_id in enumerate(archetype_ids):
        archetype = registry.get(Archetype, archetype_id)
        sheets.append(from_archetype(archetype, f"{archetype_id}_{i}", archetype.name))
    return sheets


def foes_from_creatures(registry: Registry, creature_ids: Sequence[str]) -> list[CharacterSheet]:
    return [from_creature(registry.get(Creature, c), c) for c in creature_ids]


def run_combat(
    engine: CombatEngine,
    choose: Chooser,
    *,
    on_event: Callable[[CombatEvent], None] | None = None,
    on_turn_start: Callable[[], None] | None = None,
    max_turns: int = MAX_TURNS,
) -> CombatResult | None:
    """Play the fight to its end; None when it passes `max_turns` (a timeout).

    Events reach `on_event` in order, after each turn starts and after each action.
    Exceptions from `choose` propagate.
    """
    delivered = 0

    def flush() -> None:
        nonlocal delivered
        if on_event is not None:
            for event in engine.state.log[delivered:]:
                on_event(event)
        delivered = len(engine.state.log)

    while not engine.is_over:
        if engine.state.turns >= max_turns:
            return None
        if on_turn_start is not None:
            on_turn_start()
        actor = engine.next_turn()
        flush()
        if actor is None:
            break
        engine.act(actor, choose(engine, actor))
        flush()
    return engine.result() if engine.is_over else None
