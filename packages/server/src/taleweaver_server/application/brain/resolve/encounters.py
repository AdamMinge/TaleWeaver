"""Encounters that open a screen: a fight starting, a shop opening."""

from taleweaver_engine.content import Creature
from taleweaver_engine.economy.prices import price_of

from taleweaver_server.domain.plan import (
    OpenShop,
    StartCombat,
)
from taleweaver_server.domain.world import EntityKind, EntityStatus

from ...fight import RATING_SEEDS, fight_rating, setup_fight
from ..state import TurnState
from ._base import (
    MAX_FOES,
    MAX_WARES,
    Applied,
    OpRejectedError,
    resolves,
)
from ._shared import (
    _change,
    _count,
    _entity,
    _item,
    _touch,
)


@resolves(StartCombat)
def _start_combat(op: StartCombat, state: TurnState) -> Applied:
    if state.number == 0:
        raise OpRejectedError("no fight in the opening scene")
    if state.fight is not None:
        raise OpRejectedError("only one fight can start in a turn")
    if state.state.pending_fight is not None:
        raise OpRejectedError("a fight is already going on")
    if not 1 <= len(op.foes) <= MAX_FOES:
        raise OpRejectedError(f"a fight needs 1 to {MAX_FOES} foes")
    for spec in op.foes:
        if state.registry.find(Creature, spec.creature) is None:
            raise OpRejectedError(f"unknown creature '{spec.creature}'")
    if not any(s.hp is None or s.hp > 0 for s in state.party.values()):
        raise OpRejectedError("no one in the party can fight")
    fight = setup_fight(
        state.registry,
        list(state.party.values()),
        state.inventory,
        [(spec.creature, spec.name, spec.boss) for spec in op.foes],
        state.dice.snapshot(),  # Record sets the turn's last dice, party and inventory
        can_flee=op.can_flee,
        started_turn=state.number,
        rating="",
        opened=False,  # the party first chooses how to meet it
    )
    rating = fight_rating(fight, state.registry, state.dice.d(RATING_SEEDS, "fight_rating"))
    state.fight = fight.model_copy(update={"rating": str(rating)})
    foes = ", ".join(sheet.name for sheet in fight.foes)
    return Applied(
        f"a {rating.label} fight begins: {foes} ({rating})", (_change("A fight begins!"),)
    )


@resolves(OpenShop)
def _open_shop(op: OpenShop, state: TurnState) -> Applied:
    merchant = _entity(state, op.merchant)
    if merchant.kind != EntityKind.PERSON:
        raise OpRejectedError(f"'{op.merchant}' isn't a person")
    if merchant.status == EntityStatus.GONE:
        raise OpRejectedError(f"{merchant.name} is gone")
    if len(op.stock) > MAX_WARES:
        raise OpRejectedError(f"at most {MAX_WARES} wares")
    stock: dict[str, int] = {}
    wares: list[str] = []
    for line in op.stock:
        item = _item(state, line.item)
        count = _count(line.count)
        price = price_of(item, state.registry)
        if price <= 0:
            raise OpRejectedError(f"{item.name} has no price")
        if item.id in stock:
            raise OpRejectedError(f"{item.name} is listed twice")
        stock[item.id] = count
        wares.append(f"{item.name} \u00d7{count} at {price}")
    _touch(state, merchant, shop=stock)
    selling = ", ".join(wares) if wares else "nothing (buying only)"
    lines = () if merchant.secret else (_change(f"{merchant.name} will trade — /shop"),)
    return Applied(f"{merchant.name} trades: {selling}", lines)
