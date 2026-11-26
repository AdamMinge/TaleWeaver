"""Which target tuples an actor may pick for a targeting mode."""

from collections.abc import Sequence

from ..content import Targeting
from ..effects import EffectBase, ReviveEffect
from .combatant import Combatant
from .state import CombatState


def targets_for(  # noqa: PLR0911 - one return per targeting mode
    state: CombatState, actor: Combatant, targeting: Targeting, effects: Sequence[EffectBase]
) -> list[tuple[str, ...]]:
    """Every legal target tuple; [] when nobody can be targeted. `one_ally` with a revive
    targets fallen allies only; `random_enemy` yields () (rolled when it resolves)."""
    opponents = [c.id for c in state.opponents_of(actor)]
    match targeting:
        case Targeting.ONE_ENEMY:
            return [(t,) for t in opponents]
        case Targeting.ONE_ALLY:
            if any(isinstance(e, ReviveEffect) for e in effects):
                return [(c.id,) for c in state.allies_of(actor, alive=False) if not c.alive]
            return [(c.id,) for c in state.allies_of(actor)]
        case Targeting.SELF:
            return [(actor.id,)]
        case Targeting.ALL_ENEMIES:
            return [tuple(opponents)] if opponents else []
        case Targeting.ALL_ALLIES:
            allies = tuple(c.id for c in state.allies_of(actor))
            return [allies] if allies else []
        case Targeting.RANDOM_ENEMY:
            return [()] if opponents else []
