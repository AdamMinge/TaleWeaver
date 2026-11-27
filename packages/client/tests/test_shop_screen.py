"""The shop screen: pure renderers, then keys through Textual's pilot."""

from typing import Any

from taleweaver_client.ui.shop import (
    LEAVE_FIRST,
    ShopScreen,
    render_basket,
    render_card,
    render_column,
)
from taleweaver_protocol import ShopIntent, ShopLine, ShopView
from textual.app import App
from textual.screen import Screen
from textual.widgets import Static

TIMES = chr(0xD7)  # the multiplication sign
ARROW = "→"


def ware(item: str, name: str, price: int, count: int, basket: int = 0, **kw: Any) -> ShopLine:
    return ShopLine(
        item=item,
        name=name,
        price=price,
        count=count,
        basket=basket,
        about=kw.pop("about", [("Price", str(price))]),
        **kw,
    )


def a_view(**kw: Any) -> ShopView:
    base: dict[str, Any] = {
        "merchant": "oda",
        "merchant_name": "Oda",
        "attitude": "neutral",
        "haggle": "",
        "can_haggle": True,
        "member": "hero",
        "members": [("hero", "Mira"), ("haske", "Haske")],
        "wares": [
            ware("axe", "Axe", 12, 1, compare=[("Attack", f"slash 4 {ARROW} slash 6")]),
            ware("potion", "Potion", 8, 3),
        ],
        "bag": [ware("potion", "Potion", 4, 2), ware("pebble", "Pebble", 0, 1, note="won't buy")],
        "buys": {},
        "sells": {},
        "total": 0,
        "coins": 50,
        "currency": "gold",
        "problem": "The basket is empty.",
        "done": "",
    }
    return ShopView.model_validate(base | kw)


# --- pure renderers ---------------------------------------------------------------


def test_column_rows() -> None:
    lines = [ware("axe", "Axe", 12, 0, basket=1), ware("potion", "Potion", 8, 3, note="sold out")]
    text = render_column(lines, cursor=1, focused=True)
    rows = text.plain.splitlines()
    assert rows[0].startswith("Axe") and "12" in rows[0] and f"{TIMES}1" in rows[0]
    assert rows[1].startswith("Potion") and "sold out" in rows[1]
    cursor = next(s for s in text.spans if "reverse" in str(s.style))
    assert text.plain[cursor.start : cursor.end].startswith("Potion")
    assert "(nothing)" in render_column([], cursor=0, focused=False).plain


def test_card_with_compare_rows() -> None:
    view = a_view()
    card = render_card(view.wares[0], view).plain
    assert card.startswith("Axe") and "Price  12" in card
    assert "For Mira:" in card and f"Attack  slash 4 {ARROW} slash 6" in card
    plain = render_card(view.wares[1], view).plain
    assert "For Mira" not in plain


def test_basket_line_forms() -> None:
    assert "Basket empty" in render_basket(a_view()).plain
    pay = a_view(buys={"potion": 2}, sells={"potion": 1}, total=12, problem="")
    text = render_basket(pay).plain
    assert f"Buying: Potion {TIMES}2" in text and "Selling: Potion" in text
    assert "Pay 12 gold" in text and "purse 50 gold" in text
    assert (
        "Receive 4 gold" in render_basket(a_view(sells={"potion": 1}, total=-4, problem="")).plain
    )
    assert (
        "Even" in render_basket(a_view(buys={"potion": 1}, sells={"potion": 2}, problem="")).plain
    )
    poor = render_basket(
        a_view(buys={"axe": 1}, total=12, problem="Not enough gold: 12 needed, 5 held.")
    )
    assert "Not enough gold" in poor.plain
    done = render_basket(a_view(done="Mira buys Axe from Oda for 12 gold.")).plain
    assert "Mira buys Axe" in done


# --- the screen, with keys -------------------------------------------------------


class Host(App[None]):
    def __init__(self, first: Screen[None]) -> None:
        super().__init__()
        self.first = first

    def on_mount(self) -> None:
        self.push_screen(self.first)


def shop_host(view: ShopView) -> tuple[Host, ShopScreen, list[ShopIntent]]:
    sent: list[ShopIntent] = []

    async def send(intent: ShopIntent) -> None:
        sent.append(intent)

    screen = ShopScreen(view, send)
    return Host(screen), screen, sent


async def test_add_remove_and_switch_columns_send_looks_with_the_basket() -> None:
    app, screen, sent = shop_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("down", "enter")
        await pilot.pause()
        assert sent[-1] == ShopIntent(
            merchant="oda", action="look", buys={"potion": 1}, member="hero"
        )
        screen.update_view(a_view(buys={"potion": 1}, total=8, problem=""))
        await pilot.press("plus")
        await pilot.pause()
        assert sent[-1].buys == {"potion": 2}
        screen.update_view(a_view(buys={"potion": 2}, total=16, problem=""))
        await pilot.press("minus")
        await pilot.pause()
        assert sent[-1].buys == {"potion": 1}
        screen.update_view(a_view(buys={"potion": 1}, total=8, problem=""))
        await pilot.press("tab", "enter")
        await pilot.pause()
        assert sent[-1].sells == {"potion": 1} and sent[-1].buys == {"potion": 1}


async def test_haggle_pay_and_member_keys() -> None:
    app, screen, sent = shop_host(a_view(buys={"potion": 1}, total=8, problem=""))
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("h")
        await pilot.pause()
        assert sent[-1].action == "haggle" and sent[-1].buys == {"potion": 1}
        screen.update_view(a_view(buys={"potion": 1}, total=8, problem=""))
        await pilot.press("m")
        await pilot.pause()
        assert sent[-1].action == "look" and sent[-1].member == "haske"
        screen.update_view(a_view(buys={"potion": 1}, total=8, problem="", member="haske"))
        await pilot.press("p")
        await pilot.pause()
        assert sent[-1].action == "pay" and sent[-1].member == "haske"


async def test_escape_asks_first_with_a_basket() -> None:
    app, screen, _ = shop_host(a_view(buys={"potion": 1}, total=8, problem=""))
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert LEAVE_FIRST in str(screen.query_one("#notice", Static).render())
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not screen
    empty_app, empty, _ = shop_host(a_view())
    async with empty_app.run_test(size=(100, 30)) as pilot:
        await pilot.press("escape")
        await pilot.pause()
        assert empty_app.screen is not empty


async def test_waiting_ignores_sending_keys() -> None:
    app, screen, sent = shop_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("enter", "enter", "h", "p")
        await pilot.pause()
        assert len(sent) == 1
        screen.show_error("Oda isn't trading here now.")
        await pilot.pause()
        assert "isn't trading" in str(screen.query_one("#notice", Static).render())
        await pilot.press("h")
        await pilot.pause()
    assert len(sent) == 2


async def test_the_cursor_follows_the_item_after_an_update() -> None:
    app, screen, sent = shop_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("down")  # on the potion
        wares = [ware("antidote", "Antidote", 5, 1), *a_view().wares]
        screen.update_view(a_view(wares=wares))
        await pilot.press("enter")
        await pilot.pause()
    assert sent[-1].buys == {"potion": 1}
