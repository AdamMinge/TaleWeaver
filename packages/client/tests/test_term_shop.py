"""The inline shop screen: pure renderers, then keys through the pipe."""

from typing import Any

from taleweaver_client.term.frame import CHOSEN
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
    assert "12" in rows[0] and f"{TIMES}0" in rows[0]
    assert "sold out" in rows[1]
    assert rows[1].startswith(f"{CHOSEN} Potion") and rows[0].startswith("  Axe")
    assert "●" in rows[0] and "+1" in rows[0]  # the price's coin, what's in the basket
    assert not render_column(lines, 1, False, THEME)[1].plain.startswith(CHOSEN)  # other side
    assert "(nothing)" in render_column([], 0, False, THEME)[0].plain


def test_card_with_compare_rows() -> None:
    view = a_view()
    card = "\n".join(r.plain for r in render_card(view.wares[0], view, THEME))
    assert card.startswith("Axe") and "Price   12" in card  # labels line up
    assert f"Attack  slash 4 {ARROW} slash 6" in card  # "For Mira" is the card box's title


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


# --- the framed look (plan 12) ---------------------------------------------------------------


def shop_lines(view: ShopView, rows: int, columns: int = 80, cursor: int = 0) -> list[str]:
    with term(rows=rows, columns=columns) as (io, _, _, _):
        screen = ShopScreen(io, THEME, view, Sent())
        screen.cursor["wares"] = cursor
        return drawn(screen, rows=rows, columns=columns).rstrip("\n").split("\n")


def test_shop_draws_framed_sections() -> None:
    lines = shop_lines(a_view(), 24)
    assert lines[0].startswith("╭─ SHOP") and "Oda" in lines[0]
    assert any("╭─ WARES" in line and "╭─ YOUR BAG" in line for line in lines)
    assert any("╭─ FOR Mira" in line for line in lines)
    joined = "\n".join(lines)
    assert f"{CHOSEN} Axe" in joined and "●" in joined and "purse" in joined
    assert all(len(line) <= 80 for line in lines) and len(lines) <= 23


def test_a_short_terminal_goes_compact_and_keeps_the_cursor() -> None:
    many = [ware(f"w{i}", f"Ware {i}", i, 1) for i in range(30)]
    lines = shop_lines(a_view(wares=many), 12, cursor=20)
    joined = "\n".join(lines)
    assert "━ SHOP" in joined and "╭" not in joined
    assert f"{CHOSEN} Ware 20" in joined and len(lines) <= 11


def test_a_long_bag_does_not_starve_the_card_and_the_hint_fits() -> None:
    bag = [ware(f"b{i}", f"Thing {i}", i, 1) for i in range(15)]
    lines = shop_lines(a_view(bag=bag), 24)
    joined = "\n".join(lines)
    assert "Price" in joined and "Attack" in joined  # the card's rows, not just its name
    assert lines[-1].endswith("Esc leave")
