"""Checks and opposed checks."""

from taleweaver_engine.checks import Outcome, resolve_check, resolve_opposed

from taleweaver_server.domain.plan import (
    DC_TIERS,
    Check,
    OpposedCheck,
)

from ..state import TurnState
from ._base import (
    Applied,
    OpRejectedError,
    resolves,
)
from ._shared import (
    _bonus,
    _entity,
    _member,
    _roll,
    _touch,
)


@resolves(Check)
def _check(op: Check, state: TurnState) -> Applied:
    sheet = _member(state, op.who)
    value, rank, tested = _bonus(state, sheet, op.attribute, op.skill)
    r = resolve_check(state.dice, value, rank, DC_TIERS[op.dc], label=op.label)
    line = f"{sheet.name} — {tested} {r.total} vs {r.dc}: {r.outcome}"
    return Applied(f"{line} ({op.reason})", (_roll(line, r.outcome),), r.outcome)


@resolves(OpposedCheck)
def _opposed(op: OpposedCheck, state: TurnState) -> Applied:
    sheet = _member(state, op.who)
    them = _entity(state, op.against)
    if them.sheet is None:
        raise OpRejectedError(f"'{op.against}' has no sheet to roll with")
    mine = _bonus(state, sheet, op.attribute, op.skill)
    theirs = _bonus(state, them.sheet, op.their_attribute, op.their_skill)
    if them.secret:  # the party faces them now: their name is on the roll line
        them = _touch(state, them, secret=False)
    r = resolve_opposed(state.dice, mine[:2], theirs[:2], label=op.label)
    winner = sheet.name if r.attacker_wins else them.name
    line = f"{sheet.name} {r.attacker_total} vs {them.name} {r.defender_total}: {winner} wins"
    outcome = Outcome.SUCCESS if r.attacker_wins else Outcome.FAIL
    return Applied(f"{line} ({op.reason})", (_roll(line, outcome),), outcome)
