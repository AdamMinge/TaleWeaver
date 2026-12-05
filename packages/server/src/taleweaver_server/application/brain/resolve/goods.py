"""Items, coin, XP and reward items."""

from taleweaver_engine.economy.rewards import coin_amount, reward_item, xp_amount
from taleweaver_engine.progression import add_xp

from taleweaver_server.domain.plan import (
    AwardXp,
    GiveCoin,
    GiveItem,
    GiveRewardItem,
    TakeCoin,
    TakeItem,
)

from ..state import TurnState
from ._base import (
    Applied,
    OpRejectedError,
    resolves,
)
from ._shared import (
    _change,
    _count,
    _item,
)


@resolves(GiveItem)
def _give_item(op: GiveItem, state: TurnState) -> Applied:
    item, count = _item(state, op.item), _count(op.count)
    state.inventory[item.id] = state.inventory.get(item.id, 0) + count
    return Applied(f"the party gains {count} x {item.name}", (_change(f"+{count} {item.name}"),))


@resolves(TakeItem)
def _take_item(op: TakeItem, state: TurnState) -> Applied:
    item, count = _item(state, op.item), _count(op.count)
    have = state.inventory.get(item.id, 0)
    if have < count:
        raise OpRejectedError(f"the party has only {have} {item.id}")
    if have == count:
        del state.inventory[item.id]
    else:
        state.inventory[item.id] = have - count
    return Applied(f"the party loses {count} x {item.name}", (_change(f"-{count} {item.name}"),))


@resolves(GiveCoin)
def _give_coin(op: GiveCoin, state: TurnState) -> Applied:
    amount = coin_amount(op.size, state.party_level(), state.dice, state.game.rewards)
    state.state = state.state.model_copy(update={"coins": state.state.coins + amount})
    currency = state.game.currency
    return Applied(
        f"the party gains {amount} {currency} ({op.reason})", (_change(f"+{amount} {currency}"),)
    )


@resolves(TakeCoin)
def _take_coin(op: TakeCoin, state: TurnState) -> Applied:
    amount = coin_amount(op.size, state.party_level(), state.dice, state.game.rewards)
    coins = state.state.coins
    if coins < amount:
        raise OpRejectedError(f"the party can't pay {amount} (has {coins})")
    state.state = state.state.model_copy(update={"coins": coins - amount})
    currency = state.game.currency
    return Applied(
        f"the party pays {amount} {currency} ({op.reason})", (_change(f"-{amount} {currency}"),)
    )


@resolves(AwardXp)
def _award_xp(op: AwardXp, state: TurnState) -> Applied:
    xp = xp_amount(op.size, state.party_level(), state.game.rewards)
    lines = [_change(f"+{xp} XP")]
    for id, sheet in state.party.items():
        if sheet.hp == 0:
            continue
        state.party[id], gained = add_xp(sheet, xp)
        if gained:
            lines.append(_change(f"{sheet.name} reaches level {state.party[id].level}"))
    return Applied(f"each living member gains {xp} XP ({op.reason})", tuple(lines))


@resolves(GiveRewardItem)
def _give_reward_item(op: GiveRewardItem, state: TurnState) -> Applied:
    level = state.party_level()
    item = reward_item(op.size, level, state.registry, state.dice, state.game.rewards)
    if item is None:
        raise OpRejectedError("no item fits that reward")
    state.inventory[item.id] = state.inventory.get(item.id, 0) + 1
    return Applied(f"the party gains {item.name}", (_change(f"+1 {item.name}"),))
