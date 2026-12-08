"""Trading with merchants: the shop view, one haggle per merchant per day, and paying.

The basket is the client's input: each change sends the whole basket, and the view
echoes it back clamped to the merchant's stock and the party's bag. Prices come only from
the engine (`price_of`, moved by the day's haggle); nothing about a basket is stored.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from uuid import UUID

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Item, Skill
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.haggle import HAGGLE_SKILL, Attitude, haggle
from taleweaver_engine.economy.prices import buy_price, price_of, sell_price
from taleweaver_engine.equipment import WEARABLE, can_equip, preview
from taleweaver_protocol import (
    RollSide,
    RollView,
    ScreenState,
    ServerMessage,
    ShopIntent,
    ShopLine,
    ShopView,
)

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import NewBlock, StoredBlock
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus, leaning

from .brain.resolve import TONE_BY_OUTCOME
from .command_base import CommandContext, echo
from .games import GameWorld, closed_reason, locked_world
from .pictures.paths import game_picture
from .views import item_rows

NO_MERCHANT = "No merchant here."
EMPTY = "The basket is empty."
NO_HAGGLER = "No one here can haggle."
CHANGED = "The stock or your bag changed — check the basket and pay again."
MINUS = "\u2212"
TIMES = "\u00d7"


class TradeError(DomainError):
    """A trade that can't happen; the message is for the player."""


# --- who trades here -----------------------------------------------------------------


def merchants_here(world: GameWorld) -> list[Entity]:
    """People at the party's place, active, not secret, with a shop (by name)."""
    here = world.state.location_id
    found = [
        e
        for e in world.entities
        if e.kind == EntityKind.PERSON
        and e.status == EntityStatus.ACTIVE
        and not e.secret
        and e.shop is not None
        and here is not None
        and e.place_id == here
    ]
    return sorted(found, key=lambda e: e.name)


def find_merchant(world: GameWorld, wanted: str) -> Entity:
    here = merchants_here(world)
    q = wanted.strip().lower()
    if q:
        for test in (
            lambda e: q in (e.id, e.name.lower()),
            lambda e: e.id.startswith(q) or e.name.lower().startswith(q),
        ):
            found = [e for e in here if test(e)]
            if found:
                return found[0]
        raise TradeError(f"No one called {echo(wanted)} trades here.")
    if not here:
        raise TradeError(NO_MERCHANT)
    if len(here) > 1:
        raise TradeError(f"Which merchant? {', '.join(e.name for e in here)}")
    return here[0]


def _check_open(world: GameWorld) -> None:
    if reason := closed_reason(world):
        raise TradeError(reason)


# --- the view --------------------------------------------------------------------------


def haggle_pct(world: GameWorld, merchant: Entity) -> int | None:
    """Today's haggle with this merchant, in percent; None when there was none today."""
    done = world.state.haggles.get(merchant.id)
    if done is None or done.get("day") != world.state.clock.day:
        return None
    return int(done.get("pct", 0))


def haggle_line(merchant: Entity, pct: int) -> str:
    if pct == 0:
        return f"{merchant.name}'s prices unchanged today."
    sign = MINUS if pct < 0 else "+"
    return f"{merchant.name}'s prices {sign}{abs(pct)}% today."


def _leaning(world: GameWorld, merchant: Entity) -> Attitude:
    """The merchant's attitude, moved a step toward the party's standing with their faction."""
    faction = next((e for e in world.entities if e.id == merchant.faction_id), None)
    return leaning(merchant, faction)


def _living(world: GameWorld) -> list[CharacterSheet]:
    return [s for s in world.party if s.hp is None or s.hp > 0]


def _named(world: GameWorld, ids: Mapping[str, int]) -> list[tuple[str, Item]]:
    items = [(i, world.registry.find(Item, i)) for i in ids]
    return sorted(((i, item) for i, item in items if item is not None), key=lambda p: p[1].name)


def _card(
    item: Item, member: CharacterSheet, world: GameWorld
) -> tuple[str, list[tuple[str, str]]]:
    """(note, compare rows) for wearing `item` instead of what `member` wears now."""
    if item.slot not in WEARABLE:
        return "", []
    reason = can_equip(member, item)
    if reason:
        return reason, []
    rows = [(c.label, f"{c.before} → {c.after}") for c in preview(member, item, world.registry)]
    return "", rows


@dataclass(frozen=True)
class _Priced:
    view: ShopView
    paid: int  # for the buys
    earned: int  # for the sells


@dataclass(frozen=True)
class Basket:
    """What the player put in the basket, and whose gear the cards compare against."""

    buys: Mapping[str, int]
    sells: Mapping[str, int]
    member_id: str


NO_BASKET = Basket(MappingProxyType({}), MappingProxyType({}), "")  # shared: read-only


def _price(world: GameWorld, merchant: Entity, basket: Basket, done: str) -> _Priced:
    buys, sells, member_id = basket.buys, basket.sells, basket.member_id
    pct = haggle_pct(world, merchant)
    today = pct or 0
    living = _living(world)
    member = next((s for s in living if s.id == member_id), living[0] if living else world.party[0])
    stock = merchant.shop or {}
    wares, taken_buys, paid = [], {}, 0
    for item_id, item in _named(world, stock):
        price = buy_price(price_of(item, world.registry), today)
        n = max(0, min(buys.get(item_id, 0), stock[item_id]))
        note, compare = _card(item, member, world)
        if stock[item_id] == 0:
            note = "sold out"
        wares.append(
            ShopLine(
                item=item_id,
                name=item.name,
                price=price,
                count=stock[item_id] - n,
                basket=n,
                note=note,
                about=item_rows(item, world.registry),
                compare=compare,
                picture=game_picture(world.game.id, "item", item_id),
            )
        )
        if n:
            taken_buys[item_id], paid = n, paid + price * n
    bag, taken_sells, earned = [], {}, 0
    for item_id, item in _named(world, world.inventory):
        held = world.inventory[item_id]
        price = sell_price(price_of(item, world.registry), today)
        n = max(0, min(sells.get(item_id, 0), held)) if price > 0 else 0
        note, compare = _card(item, member, world)
        if price == 0:
            note = "won't buy"
        bag.append(
            ShopLine(
                item=item_id,
                name=item.name,
                price=price,
                count=held - n,
                basket=n,
                note=note,
                about=item_rows(item, world.registry),
                compare=compare,
                picture=game_picture(world.game.id, "item", item_id),
            )
        )
        if n:
            taken_sells[item_id], earned = n, earned + price * n
    total, coins = paid - earned, world.state.coins
    currency = world.game.currency
    if not taken_buys and not taken_sells:
        problem = EMPTY
    elif total > coins:
        problem = f"Not enough {currency}: {total} needed, {coins} held."
    else:
        problem = ""
    can_haggle = (
        pct is None and world.registry.find(Skill, HAGGLE_SKILL) is not None and bool(living)
    )
    view = ShopView(
        merchant=merchant.id,
        merchant_name=merchant.name,
        attitude=_leaning(world, merchant).value,
        haggle=haggle_line(merchant, pct) if pct is not None else "",
        can_haggle=can_haggle,
        member=member.id,
        members=[(s.id, s.name) for s in living],
        wares=wares,
        bag=bag,
        buys=taken_buys,
        sells=taken_sells,
        total=total,
        coins=coins,
        currency=currency,
        problem=problem,
        done=done,
    )
    return _Priced(view, paid, earned)


def shop_view(world: GameWorld, merchant: Entity, basket: Basket, *, done: str = "") -> ShopView:
    """The merchant's shop with this basket priced (clamped to stock and the bag)."""
    return _price(world, merchant, basket, done).view


def shop_screen(world: GameWorld, wanted: str) -> ScreenState:
    """`/shop [merchant]`: the shop with an empty basket."""
    _check_open(world)
    view = shop_view(world, find_merchant(world, wanted), NO_BASKET)
    return ScreenState(screen="shop", view=view)


# --- the lines it leaves in the story --------------------------------------------------


def _listing(world: GameWorld, counts: Mapping[str, int]) -> str:
    return ", ".join(
        item.name if counts[i] == 1 else f"{item.name} {TIMES}{counts[i]}"
        for i, item in _named(world, counts)
    )


def trade_line(world: GameWorld, merchant: Entity, priced: _Priced) -> str:
    view, buyer = priced.view, world.party[0].name
    coin = f"{abs(view.total)} {view.currency}"
    if not view.sells:
        return f"{buyer} buys {_listing(world, view.buys)} from {merchant.name} for {coin}."
    if not view.buys:
        return f"{buyer} sells {_listing(world, view.sells)} to {merchant.name} for {coin}."
    if view.total > 0:
        money = f"paying {coin}"
    elif view.total < 0:
        money = f"receiving {coin}"
    else:
        money = "paying nothing"
    return (
        f"{buyer} buys {_listing(world, view.buys)} from {merchant.name} "
        f"and sells {_listing(world, view.sells)}, {money}."
    )


# --- the service -------------------------------------------------------------------------


@dataclass(frozen=True)
class TradeStep:
    screen: ScreenState
    blocks: list[StoredBlock]  # what it left in the story


def _merchant(world: GameWorld, merchant_id: str) -> Entity:
    found = next((e for e in merchants_here(world) if e.id == merchant_id), None)
    if found is None:
        raise TradeError(f"{echo(merchant_id)} isn't trading here now.")
    return found


class TradeService:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def act(self, game_id: UUID, owner_id: UUID, intent: ShopIntent) -> TradeStep:
        async with locked_world(self._uow_factory, game_id, owner_id, TradeError) as (uow, world):
            merchant = _merchant(world, intent.merchant)
            if intent.action == "look":
                view = shop_view(world, merchant, Basket(intent.buys, intent.sells, intent.member))
                return TradeStep(ScreenState(screen="shop", view=view), [])
            if intent.action == "haggle":
                after, blocks, done = await self._haggle(uow, world, merchant)
                buys, sells = intent.buys, intent.sells
            else:
                after, blocks, done = await self._pay(uow, world, merchant, intent)
                buys, sells = {}, {}
            await uow.commit()
        merchant = _merchant(after, intent.merchant)
        view = shop_view(after, merchant, Basket(buys, sells, intent.member), done=done)
        return TradeStep(ScreenState(screen="shop", view=view), blocks)

    async def _haggle(
        self, uow: UnitOfWork, world: GameWorld, merchant: Entity
    ) -> tuple[GameWorld, list[StoredBlock], str]:
        if haggle_pct(world, merchant) is not None:
            raise TradeError(f"You've already haggled with {merchant.name} today.")
        skill = world.registry.find(Skill, HAGGLE_SKILL)
        living = _living(world)
        if skill is None or not living:
            raise TradeError(NO_HAGGLER)
        dice = Dice.restore(world.state.dice)
        result = haggle(living, skill, _leaning(world, merchant), dice)
        talker = next(s for s in living if s.id == result.haggler_id)
        check = result.check
        roll = f"{talker.name} — {skill.name} {check.total} vs {check.dc}: {check.outcome}"
        side = RollSide(
            name=talker.name,
            natural=check.natural,
            bonuses=[
                (skill.attribute.value.title(), check.attribute),
                (skill.name, check.skill_rank),
            ],
            total=check.total,
        )
        dice_shown = RollView(
            sides=[side],
            dc=check.dc,
            outcome=str(check.outcome),
            reason=f"haggling with {merchant.name}",
        )
        line = haggle_line(merchant, result.pct)
        haggles = {
            **world.state.haggles,
            merchant.id: {"day": world.state.clock.day, "pct": result.pct},
        }
        state = world.state.model_copy(update={"dice": dice.snapshot(), "haggles": haggles})
        await uow.games.save_state(state)
        blocks = await uow.story.append(
            world.game.id,
            state.turn,
            [
                NewBlock(
                    kind="roll", text=roll, tone=TONE_BY_OUTCOME[check.outcome], roll=dice_shown
                ),
                NewBlock(kind="change", text=line),
            ],
            self._clock(),
        )
        return replace(world, state=state), blocks, line

    async def _pay(
        self, uow: UnitOfWork, world: GameWorld, merchant: Entity, intent: ShopIntent
    ) -> tuple[GameWorld, list[StoredBlock], str]:
        priced = _price(world, merchant, Basket(intent.buys, intent.sells, intent.member), "")
        view = priced.view
        asked_buys = {i: n for i, n in intent.buys.items() if n > 0}
        asked_sells = {i: n for i, n in intent.sells.items() if n > 0}
        if (asked_buys, asked_sells) != (view.buys, view.sells) and (asked_buys or asked_sells):
            raise TradeError(CHANGED)
        if view.problem:
            raise TradeError(view.problem)
        game_id = world.game.id
        stock = dict(merchant.shop or {})
        for item_id, n in view.sells.items():  # sales first: their coin pays for the buys
            await uow.inventory.change(game_id, item_id, -n)
            stock[item_id] = stock.get(item_id, 0) + n
        for item_id, n in view.buys.items():
            await uow.inventory.change(game_id, item_id, n)
            stock[item_id] -= n
        line = trade_line(world, merchant, priced)
        state = world.state.model_copy(update={"coins": world.state.coins - view.total})
        await uow.games.save_state(state)
        await uow.entities.put(merchant.model_copy(update={"shop": stock}))
        blocks = await uow.story.append(
            game_id, state.turn, [NewBlock(kind="change", text=line)], self._clock()
        )
        world = replace(
            world,
            state=state,
            inventory=await uow.inventory.counts(game_id),
            entities=tuple(await uow.entities.list(game_id)),
        )
        return world, blocks, line


@dataclass(frozen=True)
class ShopCommand:
    """`/shop [merchant]`: its answer is the shop screen, not a panel."""

    name: str = "shop"
    usage: str = "/shop [merchant]"
    help: str = "trade with a merchant here"
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        return [shop_screen(ctx.world, " ".join(args))]
