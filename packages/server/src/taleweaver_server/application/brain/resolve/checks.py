"""Checks and opposed checks."""

from taleweaver_engine.checks import Outcome, resolve_check, resolve_opposed
from taleweaver_protocol import RollSide, RollView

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


def _spend_luck(state: TurnState) -> bool:
    """Whether this roll is lucky: the party asked for it and has a point, which it spends."""
    held = state.state
    if not (held.lucky and held.luck > 0):
        return False
    state.state = held.model_copy(update={"luck": held.luck - 1, "lucky": False})
    return True


@resolves(Check)
def _check(op: Check, state: TurnState) -> Applied:
    sheet = _member(state, op.who)
    bonus = _bonus(state, sheet, op.attribute, op.skill)
    lucky = _spend_luck(state)
    r = resolve_check(
        state.dice, bonus.value, bonus.rank, DC_TIERS[op.dc], label=op.label, lucky=lucky
    )
    line = f"{sheet.name} — {bonus.tested} {r.total} vs {r.dc}: {r.outcome}"
    side = RollSide(
        name=sheet.name, natural=r.natural, dropped=r.dropped, bonuses=bonus.rows, total=r.total
    )
    dice = RollView(sides=[side], dc=r.dc, outcome=str(r.outcome), reason=op.reason)
    return Applied(f"{line} ({op.reason})", (_roll(line, r.outcome, dice),), r.outcome)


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
    r = resolve_opposed(state.dice, mine[:2], theirs[:2], label=op.label, lucky=_spend_luck(state))
    winner = sheet.name if r.attacker_wins else them.name
    line = f"{sheet.name} {r.attacker_total} vs {them.name} {r.defender_total}: {winner} wins"
    outcome = Outcome.SUCCESS if r.attacker_wins else Outcome.FAIL
    sides = [
        RollSide(
            name=sheet.name,
            natural=r.attacker_natural,
            dropped=r.attacker_dropped,
            bonuses=mine.rows,
            total=r.attacker_total,
        ),
        RollSide(
            name=them.name, natural=r.defender_natural, bonuses=theirs.rows, total=r.defender_total
        ),
    ]
    dice = RollView(sides=sides, outcome=f"{winner} wins", reason=op.reason)
    return Applied(f"{line} ({op.reason})", (_roll(line, outcome, dice),), outcome)
