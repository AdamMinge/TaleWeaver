"""Resolve: apply a plan's operations through the rules engine, with the game's dice.

Each operation type has one resolver, registered by type (as the engine does with
effects). A resolver checks everything before it changes anything and raises `OpRejectedError`
when the operation can't happen; the operation is then dropped (its error goes to the
repair round and the narrator) and nothing it touched changes, the dice included.
"""

import typing
from collections.abc import Mapping

from taleweaver_engine.checks import Outcome
from taleweaver_engine.dice import Dice

from taleweaver_server.domain.models import NewBlock
from taleweaver_server.domain.plan import Operation, OpResult, TurnPlan

from ..state import TurnState
from . import checks, encounters, goods, party, world  # noqa: F401 - each registers its resolvers
from ._base import _RESOLVERS, MAX_PARTY, Applied, OpRejectedError, Resolution, registered, resolves
from ._shared import TONE_BY_OUTCOME


def resolve(
    plan: TurnPlan, state: TurnState, round: int, *, outcomes: Mapping[str, Outcome] = {}
) -> Resolution:
    """Apply `plan` to `state` (mutated); `outcomes` holds earlier rounds' checks."""
    known = dict(outcomes)
    labels: set[str] = set()
    unrolled: set[str] = set()  # checks skipped or dropped: what hangs on them is skipped
    results: list[OpResult] = []
    lines: list[NewBlock] = []
    errors: list[str] = []
    for index, op in enumerate(plan.operations):
        snapshot = state.dice.snapshot()
        try:
            gate = op.when
            label = getattr(op, "label", None)
            if gate.check in unrolled:
                if label is not None and label not in known:
                    unrolled.add(label)
                summary = f"skipped: '{gate.check}' was never rolled"
                results.append(
                    OpResult(round=round, index=index, op=op.op, status="skipped", summary=summary)
                )
                continue
            if gate.check and gate.check not in known:
                raise OpRejectedError(f"gate on unknown check '{gate.check}'")
            if gate.check and known[gate.check] not in gate.outcomes:
                if label is not None and label not in known:
                    unrolled.add(label)
                summary = f"skipped: '{gate.check}' came out {known[gate.check]}"
                results.append(
                    OpResult(round=round, index=index, op=op.op, status="skipped", summary=summary)
                )
                continue
            if label is not None and label in labels:
                raise OpRejectedError(f"duplicate check label '{label}'")
            applied = _RESOLVERS[type(op)](op, state)
        except OpRejectedError as e:
            state.dice = Dice.restore(snapshot)  # a dropped operation rolls nothing
            label = getattr(op, "label", None)
            if label is not None and label not in known:
                unrolled.add(label)
            errors.append(f"op {index} ({op.op}): {e}")
            results.append(
                OpResult(
                    round=round,
                    index=index,
                    op=op.op,
                    status="dropped",
                    summary=f"did not happen: {e}",
                    error=str(e),
                )
            )
            continue
        if label is not None and applied.outcome is not None:
            labels.add(label)
            known[label] = applied.outcome
        lines.extend(applied.lines)
        results.append(
            OpResult(
                round=round,
                index=index,
                op=op.op,
                status="applied",
                summary=applied.summary,
                outcome=applied.outcome,
            )
        )
    return Resolution(tuple(results), tuple(lines), tuple(errors), known)


_MISSING = [
    t.__name__ for t in typing.get_args(typing.get_args(Operation)[0]) if t not in _RESOLVERS
]


if _MISSING:  # every operation the model may send must have a resolver
    raise TypeError(f"no resolver for: {', '.join(_MISSING)}")

__all__ = [
    "MAX_PARTY",
    "TONE_BY_OUTCOME",
    "Applied",
    "OpRejectedError",
    "Resolution",
    "registered",
    "resolve",
    "resolves",
]
