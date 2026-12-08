"""Trading: the shop view, haggling once a day, and paying for a whole basket."""

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import FIGHT_ENTRIES, pack_files
from taleweaver_engine.checks import resolve_check
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.haggle import HAGGLE_PCT, Attitude
from taleweaver_engine.economy.prices import buy_price, sell_price
from taleweaver_protocol import ShopIntent
from taleweaver_server.application.games import CreateGame, GameWorld, LoadGameWorld, NewGame
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.trade import (
    NO_BASKET,
    Basket,
    TradeError,
    TradeService,
    find_merchant,
    shop_view,
)
from taleweaver_server.domain.models import GameStatus
from taleweaver_server.domain.world import Entity, EntityKind

MINUS = "\u2212"


@dataclass
class Market:
    store: MemoryStore
    game_id: UUID
    owner_id: UUID
    service: TradeService

    def uow(self) -> Any:
        return memory_uow_factory(self.store)()

    async def world(self) -> GameWorld:
        return await LoadGameWorld(memory_uow_factory(self.store)).execute(
            self.game_id, owner_id=self.owner_id
        )

    async def act(self, action: str, **basket: Any) -> Any:
        intent = ShopIntent(merchant="oda", action=action, **basket)  # type: ignore[arg-type]
        return await self.service.act(self.game_id, self.owner_id, intent)

    async def put(self, entity_id: str, **update: Any) -> None:
        async with self.uow() as uow:
            entity = await uow.entities.get(self.game_id, entity_id)
            await uow.entities.put(entity.model_copy(update=update))
            await uow.commit()


def person(game_id: UUID, id: str, name: str, **kw: Any) -> Entity:
    return Entity(
        game_id=game_id,
        id=id,
        kind=EntityKind.PERSON,
        name=name,
        summary="a trader",
        place_id="wendt",
        created_turn=0,
        updated_turn=0,
        **kw,
    )


async def market(entries: str = FIGHT_ENTRIES) -> Market:
    store, clock = MemoryStore(), FakeClock()
    factory = memory_uow_factory(store)
    owner = user()
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(factory, clock).execute(pack_files(entries=entries))
    game_id = await CreateGame(factory, clock, lambda: 7).execute(
        NewGame(
            owner_id=owner.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title="T"
        )
    )
    async with factory() as uow:
        state = await uow.games.get_state(game_id)
        await uow.games.save_state(state.model_copy(update={"location_id": "wendt"}))
        await uow.entities.put(
            Entity(
                game_id=game_id,
                id="wendt",
                kind=EntityKind.PLACE,
                name="Wendt",
                summary="a river town",
                created_turn=0,
                updated_turn=0,
            )
        )
        oda = {"potion": 3, "axe": 1, "greataxe": 1}
        await uow.entities.put(person(game_id, "oda", "Oda", shop=oda))
        await uow.commit()
    return Market(store, game_id, owner.id, TradeService(factory, clock))


def line(lines: Any, item: str) -> Any:
    return next(x for x in lines if x.item == item)


async def test_view_prices_and_counts() -> None:
    m = await market()
    w = await m.world()
    view = shop_view(w, find_merchant(w, ""), Basket({"potion": 2}, {}, ""))
    assert [x.name for x in view.wares] == ["Axe", "Great Axe", "Potion"]
    potion = line(view.wares, "potion")
    assert (potion.price, potion.count, potion.basket) == (buy_price(8, 0), 1, 2)
    held = line(view.bag, "potion")
    assert (held.price, held.count, held.basket) == (sell_price(8, 0), 2, 0)
    assert ("Price", "8") in potion.about
    assert view.total == 16 and view.coins == 50 and view.problem == ""
    assert (view.merchant, view.merchant_name, view.attitude) == ("oda", "Oda", "neutral")
    assert view.can_haggle and view.haggle == "" and view.members == [("hero", "Mira")]


async def test_basket_is_clamped() -> None:
    m = await market()
    async with m.uow() as uow:
        await uow.inventory.change(m.game_id, "pebble", 1)
        await uow.commit()
    w = await m.world()
    oda = find_merchant(w, "oda")
    view = shop_view(w, oda, Basket({"potion": 9, "dragon": 1}, {"potion": 9, "pebble": 1}, ""))
    assert view.buys == {"potion": 3} and view.sells == {"potion": 2}
    assert line(view.bag, "pebble").note == "won't buy" and line(view.bag, "pebble").price == 0
    await m.put("oda", shop={"axe": 0})
    w = await m.world()
    view = shop_view(w, find_merchant(w, "oda"), Basket({"axe": 1}, {}, ""))
    assert line(view.wares, "axe").note == "sold out" and view.buys == {}
    assert view.problem == "The basket is empty."


async def test_compare_card_for_the_chosen_member() -> None:
    m = await market()
    w = await m.world()
    view = shop_view(w, find_merchant(w, ""), Basket({}, {}, "hero"))
    axe = line(view.wares, "axe")
    assert ("Attack", "slash 4 → slash 6") in axe.compare
    great = line(view.wares, "greataxe")
    assert great.compare == [] and great.note == "needs level 3 (Mira is L1)"
    assert line(view.wares, "potion").compare == []


async def test_haggle_once_a_day_moves_prices_and_saves_the_dice() -> None:
    m = await market()
    async with m.uow() as uow:
        before = await uow.games.get_state(m.game_id)
    step = await m.act("haggle")
    outcome = resolve_check(Dice.restore(before.dice), 1, 0, 12).outcome
    pct = HAGGLE_PCT[outcome]
    view = step.screen.view
    assert line(view.wares, "potion").price == buy_price(8, pct)
    assert not view.can_haggle and view.haggle == view.done
    expected = {
        -20: f"Oda's prices {MINUS}20% today.",
        -10: f"Oda's prices {MINUS}10% today.",
        0: "Oda's prices unchanged today.",
        10: "Oda's prices +10% today.",
    }[pct]
    assert view.haggle == expected
    assert [b.kind for b in step.blocks] == ["roll", "change"]
    assert step.blocks[0].text.startswith("Mira — Persuade ") and step.blocks[1].text == expected
    async with m.uow() as uow:
        after = await uow.games.get_state(m.game_id)
    assert after.dice != before.dice and after.haggles == {"oda": {"day": 1, "pct": pct}}
    with pytest.raises(TradeError, match="already haggled with Oda today"):
        await m.act("haggle")
    async with m.uow() as uow:
        clock = after.clock.model_copy(update={"day": 2})
        await uow.games.save_state(after.model_copy(update={"clock": clock}))
        await uow.commit()
    again = await m.act("haggle")
    assert again.blocks


async def test_pay_sells_first_then_buys_all_or_nothing() -> None:
    m = await market()
    async with m.uow() as uow:
        state = await uow.games.get_state(m.game_id)
        await uow.games.save_state(state.model_copy(update={"coins": 5}))
        await uow.commit()
    # 2 potions sold (4 each) and 5 coins pay for an axe (12): 8 + 5 >= 12.
    step = await m.act("pay", buys={"axe": 1}, sells={"potion": 2})
    assert [b.text for b in step.blocks] == [
        "Mira buys Axe from Oda and sells Potion \u00d72, paying 4 gold."
    ]
    view = step.screen.view
    assert (
        view.buys == {}
        and view.sells == {}
        and view.coins == 1
        and view.done == step.blocks[0].text
    )
    async with m.uow() as uow:
        oda = await uow.entities.get(m.game_id, "oda")
        bag = await uow.inventory.counts(m.game_id)
    assert oda.shop == {"potion": 5, "axe": 0, "greataxe": 1}
    assert bag.get("potion", 0) == 0 and bag["axe"] == 1
    with pytest.raises(TradeError, match=re.escape("Not enough gold: 30 needed, 1 held.")):
        await m.act("pay", buys={"greataxe": 1})
    async with m.uow() as uow:
        assert (await uow.games.get_state(m.game_id)).coins == 1
        assert (await uow.entities.get(m.game_id, "oda")).shop == oda.shop


async def test_trade_line_forms() -> None:
    m = await market()
    bought = await m.act("pay", buys={"potion": 2})
    assert bought.blocks[0].text == "Mira buys Potion \u00d72 from Oda for 16 gold."
    sold = await m.act("pay", sells={"potion": 1})
    assert sold.blocks[0].text == "Mira sells Potion to Oda for 4 gold."


async def test_a_stale_basket_is_refused() -> None:
    m = await market()
    await m.put("oda", shop={"potion": 1})
    with pytest.raises(TradeError, match="changed"):
        await m.act("pay", buys={"potion": 2})


async def test_refusals() -> None:
    m = await market()
    w = await m.world()
    with pytest.raises(TradeError, match="No one called"):
        find_merchant(w, "bram")
    async with m.uow() as uow:
        await uow.entities.put(person(m.game_id, "bram", "Bram", shop={}))
        await uow.commit()
    w = await m.world()
    with pytest.raises(TradeError, match="Which merchant\\? Bram, Oda"):
        find_merchant(w, "")
    assert find_merchant(w, "bra").id == "bram"
    await m.put("bram", secret=True)
    await m.put("oda", place_id="elsewhere")
    w = await m.world()
    with pytest.raises(TradeError, match=re.escape("No merchant here.")):
        find_merchant(w, "")
    with pytest.raises(TradeError, match="isn't trading here"):
        await m.act("look")
    await m.put("oda", place_id="wendt")
    async with m.uow() as uow:
        state = await uow.games.get_state(m.game_id)
        await uow.games.save_state(state.model_copy(update={"pending_fight": {"x": 1}}))
        await uow.commit()
    with pytest.raises(TradeError, match=re.escape("Not during a fight.")):
        await m.act("look")
    async with m.uow() as uow:
        await uow.games.save_state(state)
        await uow.games.set_status(m.game_id, GameStatus.ENDED)
        await uow.commit()
    with pytest.raises(TradeError, match=re.escape("This story has ended.")):
        await m.act("look")


async def test_no_persuade_no_haggle() -> None:
    persuade = "- {kind: skill, id: persuade, name: Persuade, attribute: presence}\n"
    assert persuade in FIGHT_ENTRIES
    m = await market(FIGHT_ENTRIES.replace(persuade, ""))
    w = await m.world()
    assert not shop_view(w, find_merchant(w, ""), Basket({}, {}, "")).can_haggle
    with pytest.raises(TradeError, match=re.escape("No one here can haggle.")):
        await m.act("haggle")


def test_empty_states_are_immutable() -> None:
    import pytest
    from taleweaver_server.application.levelup import NOTHING_STAGED
    from taleweaver_server.application.trade import NO_BASKET

    for mapping in (NO_BASKET.buys, NO_BASKET.sells, NOTHING_STAGED.raises, NOTHING_STAGED.ranks):
        with pytest.raises(TypeError):
            mapping["x"] = 1  # type: ignore[index]
    with pytest.raises(AttributeError):
        NOTHING_STAGED.learn.append("x")  # type: ignore[attr-defined]


async def test_a_guild_merchant_leans_toward_the_partys_standing_with_the_guild() -> None:
    m = await market()
    assert shop_view(await m.world(), await merchant(m), NO_BASKET).attitude == "neutral"
    async with m.uow() as uow:
        await uow.entities.put(
            Entity(
                game_id=m.game_id,
                id="guild",
                kind=EntityKind.FACTION,
                name="The River Guild",
                summary="",
                attitude=Attitude.HOSTILE,
                created_turn=0,
                updated_turn=0,
            )
        )
        await uow.commit()
    await m.put("oda", faction_id="guild")
    world = await m.world()
    assert shop_view(world, await merchant(m), NO_BASKET).attitude == "unfriendly"
    async with m.uow() as uow:
        before = await uow.games.get_state(m.game_id)
    await m.act("haggle")  # harder to talk down, as the guild's foe
    expected = resolve_check(Dice.restore(before.dice), 1, 0, 16).outcome
    async with m.uow() as uow:
        after = await uow.games.get_state(m.game_id)
    assert after.haggles["oda"]["pct"] == HAGGLE_PCT[expected]


async def merchant(m: Market) -> Entity:
    async with m.uow() as uow:
        oda = await uow.entities.get(m.game_id, "oda")
    assert oda is not None
    return oda
