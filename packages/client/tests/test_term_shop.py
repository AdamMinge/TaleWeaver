"""The inline shop screen: pure renderers, then keys through the pipe."""

from typing import Any

from taleweaver_client.term.screens.shop import (
    LEAVE_FIRST,
    ShopScreen,
    render_basket,
    render_card,
    render_column,
)
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import ShopIntent, ShopLine, ShopView
from term_helpers import DOWN, ENTER, ESC, TAB, term
from term_screen_helpers import Running, Sent, drawn

THEME = Theme(DARK, color=False)
TIMES = chr(0xD7)  # the multiplication sign
ARROW = chr(0x2192)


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


def test_column_rows() -> None:
    lines = [ware("axe", "Axe", 12, 0, basket=1), ware("potion", "Potion", 8, 3, note="sold out")]
    rows = [r.plain for r in render_column(lines, 1, True, THEME)]
    assert rows[0].startswith("Axe") and "12" in rows[0] and f"{TIMES}1" in rows[0]
    assert rows[1].startswith("Potion") and "sold out" in rows[1]
    styled = render_column(lines, 1, True, Theme(DARK))
    assert "reverse" in str(styled[1].style) or any(
        "reverse" in str(s.style) for s in styled[1].spans
    )
    assert "(nothing)" in render_column([], 0, False, THEME)[0].plain


def test_card_with_compare_rows() -> None:
    view = a_view()
    card = "\n".join(r.plain for r in render_card(view.wares[0], view, THEME))
    assert card.startswith("Axe") and "Price  12" in card
    assert "For Mira:" in card and f"Attack  slash 4 {ARROW} slash 6" in card
    assert "For Mira" not in "\n".join(r.plain for r in render_card(view.wares[1], view, THEME))


def test_basket_line_forms() -> None:
    def text(view: ShopView) -> str:
        return "\n".join(r.plain for r in render_basket(view, THEME))

    assert "Basket empty" in text(a_view())
    pay = text(a_view(buys={"potion": 2}, sells={"potion": 1}, total=12, problem=""))
    assert f"Buying: Potion {TIMES}2" in pay and "Selling: Potion" in pay
    assert "Pay 12 gold" in pay and "purse 50 gold" in pay
    assert "Receive 4 gold" in text(a_view(sells={"potion": 1}, total=-4, problem=""))
    assert "Even" in text(a_view(buys={"potion": 1}, sells={"potion": 2}, problem=""))
    poor = text(a_view(buys={"axe": 1}, total=12, problem="Not enough gold: 12 needed, 5 held."))
    assert "Not enough gold" in poor
    assert "Mira buys Axe" in text(a_view(done="Mira buys Axe from Oda for 12 gold."))


async def test_add_remove_and_switch_columns_send_looks_with_the_basket() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = ShopScreen(io, THEME, a_view(), sent)
        async with Running(screen, pipe) as press:
            await press(DOWN + ENTER)
            assert sent[-1] == ShopIntent(
                merchant="oda", action="look", buys={"potion": 1}, member="hero"
            )
            screen.update_view(a_view(buys={"potion": 1}, total=8, problem=""))
            await press("+")
            assert sent[-1].buys == {"potion": 2}
            screen.update_view(a_view(buys={"potion": 2}, total=16, problem=""))
            await press("-")
            assert sent[-1].buys == {"potion": 1}
            screen.update_view(a_view(buys={"potion": 1}, total=8, problem=""))
            await press(TAB + ENTER)
            assert sent[-1].sells == {"potion": 1} and sent[-1].buys == {"potion": 1}


async def test_haggle_pay_and_member_keys() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = ShopScreen(io, THEME, a_view(buys={"potion": 1}, total=8, problem=""), sent)
        async with Running(screen, pipe) as press:
            await press("h")
            assert sent[-1].action == "haggle" and sent[-1].buys == {"potion": 1}
            screen.update_view(a_view(buys={"potion": 1}, total=8, problem=""))
            await press("m")
            assert sent[-1].action == "look" and sent[-1].member == "haske"
            screen.update_view(a_view(buys={"potion": 1}, total=8, problem="", member="haske"))
            await press("p")
            assert sent[-1].action == "pay" and sent[-1].member == "haske"


async def test_escape_asks_first_with_a_basket() -> None:
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = ShopScreen(io, THEME, a_view(buys={"potion": 1}, total=8, problem=""), Sent())
        running = Running(screen, pipe)
        async with running as press:
            await press(ESC)
            assert not running.closed and LEAVE_FIRST in drawn(screen)
            await press(ESC)
            assert running.closed
    with term(rows=30, columns=100) as (io, pipe, _, _):
        empty = ShopScreen(io, THEME, a_view(), Sent())
        running = Running(empty, pipe)
        async with running as press:
            await press(ESC)
            assert running.closed


async def test_waiting_ignores_sending_keys() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = ShopScreen(io, THEME, a_view(), sent)
        async with Running(screen, pipe) as press:
            await press(ENTER + ENTER + "h" + "p")
            assert len(sent) == 1
            screen.show_error("Oda isn't trading here now.")
            assert "isn't trading" in drawn(screen)
            await press("h")
            assert len(sent) == 2


async def test_the_cursor_follows_the_item_after_an_update() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = ShopScreen(io, THEME, a_view(), sent)
        async with Running(screen, pipe) as press:
            await press(DOWN)  # on the potion
            wares = [ware("antidote", "Antidote", 5, 1), *a_view().wares]
            screen.update_view(a_view(wares=wares))
            await press(ENTER)
    assert sent[-1].buys == {"potion": 1}


def test_the_shop_fits_80x24_and_stacks_when_narrow() -> None:
    many = [ware(f"w{i}", f"Ware {i}", i, 1) for i in range(30)]
    with term(rows=24, columns=60) as (io, _, _, _):
        shown = drawn(ShopScreen(io, THEME, a_view(wares=many), Sent()), rows=24, columns=60)
    assert len(shown.rstrip("\n").split("\n")) <= 23 and "Ware 0" in shown
