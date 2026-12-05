"""The inline gear screen: pure renderers, then keys through the pipe."""

from typing import Any

from taleweaver_client.term.frame import CHOSEN
from taleweaver_client.term.screens.gear import GearScreen, render_bag, render_card, render_worn
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import GearIntent, GearLine, GearView, WornLine
from term_helpers import DOWN, ENTER, ESC, TAB, term
from term_screen_helpers import Running, Sent, drawn

THEME = Theme(DARK, color=False)
ARROW = chr(0x2192)
DASH = chr(0x2014)


def worn(slot: str, label: str, item: str = "", name: str = DASH, **kw: Any) -> WornLine:
    return WornLine(
        slot=slot,
        label=label,
        item=item,
        name=name,
        about=kw.get("about", []),
        compare=kw.get("compare", []),
    )


def carried(item: str, name: str, count: int, action: str, note: str = "", **kw: Any) -> GearLine:
    return GearLine(
        item=item,
        name=name,
        count=count,
        action=action,
        note=note,  # type: ignore[arg-type]
        about=kw.get("about", []),
        compare=kw.get("compare", []),
    )


def a_view(**kw: Any) -> GearView:
    base: dict[str, Any] = {
        "member": "hero",
        "members": [("hero", "Mira"), ("haske", "Haske")],
        "worn": [
            worn(
                "main_hand",
                "Main hand",
                "sword",
                "Sword",
                compare=[("Attack", f"slash 4 {ARROW} {DASH}")],
            ),
            worn("off_hand", "Off hand"),
            worn("armor", "Armor"),
            worn("accessory", "Accessory"),
        ],
        "bag": [
            carried("axe", "Axe", 1, "wear", compare=[("Attack", f"slash 4 {ARROW} slash 6")]),
            carried("bomb", "Bomb", 1, "", "only in a fight"),
            carried("potion", "Potion", 2, "drink", about=[("Use", "heal 10")]),
        ],
        "stats": [("Attack", "slash 4"), ("Max hp", "44")],
        "hp": "30/44",
        "mp": "11/11",
        "done": "",
    }
    return GearView.model_validate(base | kw)


def test_worn_and_bag_rows() -> None:
    view = a_view()
    worn_rows = [r.plain for r in render_worn(view.worn, 0, True, THEME)]
    assert worn_rows[0].startswith(f"{CHOSEN} Main hand") and "Sword" in worn_rows[0]
    assert worn_rows[1].startswith("  Off hand") and DASH in worn_rows[1]
    bag = [r.plain for r in render_bag(view.bag, 1, False, THEME)]
    assert bag[0].startswith("  Axe") and "wear" in bag[0]
    assert "only in a fight" in bag[1] and f"{chr(0xD7)}2" in bag[2] and "drink" in bag[2]
    assert "(nothing)" in render_bag([], 0, True, THEME)[0].plain


def test_card_names_what_the_change_does() -> None:
    view = a_view()

    def text(rows: Any) -> str:
        return "\n".join(r.plain for r in rows)

    off = text(render_card(view.worn[0], "worn", THEME))
    assert off.startswith("Sword") and f"slash 4 {ARROW}" in off  # IF TAKEN OFF: the title
    on = text(render_card(view.bag[0], "bag", THEME))
    assert f"slash 4 {ARROW} slash 6" in on
    assert "Use  heal 10" in text(render_card(view.bag[2], "bag", THEME))


async def test_enter_acts_per_row_and_column() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = GearScreen(io, THEME, a_view(), sent)
        async with Running(screen, pipe) as press:
            await press(ENTER)  # the sword, worn: take it off
            assert sent[-1] == GearIntent(member="hero", action="take_off", slot="main_hand")
            screen.update_view(a_view())
            await press(DOWN + ENTER)  # an empty slot: nothing to do
            assert len(sent) == 1
            await press(TAB + ENTER)  # the axe: wear it
            assert sent[-1] == GearIntent(member="hero", action="wear", item="axe")
            screen.update_view(a_view())
            await press(DOWN + ENTER)  # the bomb: only in a fight
            assert len(sent) == 2 and "only in a fight" in drawn(screen)
            await press(DOWN + ENTER)  # the potion: drink it
            assert sent[-1] == GearIntent(member="hero", action="use", item="potion")


async def test_member_keys_send_looks() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = GearScreen(io, THEME, a_view(), sent)
        async with Running(screen, pipe) as press:
            await press("]")
            assert sent[-1] == GearIntent(member="haske", action="look")
            screen.update_view(a_view(member="haske"))
            await press("[")
            assert sent[-1] == GearIntent(member="hero", action="look")


async def test_waiting_ignores_keys_and_escape_closes() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = GearScreen(io, THEME, a_view(), sent)
        running = Running(screen, pipe)
        async with running as press:
            await press(ENTER + ENTER + "]")
            assert len(sent) == 1
            screen.show_error("Mira is too hurt for that change of gear")
            assert "too hurt" in drawn(screen)
            await press(ESC)
            assert running.closed


def test_every_stat_is_shown() -> None:
    stats = [(f"Stat{i}", str(i)) for i in range(13)]
    with term(rows=30, columns=80) as (io, _, _, _):
        shown = drawn(GearScreen(io, THEME, a_view(stats=stats), Sent()), rows=30, columns=80)
    assert all(f"Stat{i} {i}" in shown for i in range(13))


# --- the framed look (plan 12) ---------------------------------------------------------------


def gear_lines(view: GearView, rows: int, columns: int = 80) -> list[str]:
    with term(rows=rows, columns=columns) as (io, _, _, _):
        return (
            drawn(GearScreen(io, THEME, view, Sent()), rows=rows, columns=columns)
            .rstrip("\n")
            .split("\n")
        )


def test_gear_draws_framed_sections() -> None:
    lines = gear_lines(a_view(), 24)
    assert lines[0].startswith("╭─ GEAR") and "Mira" in lines[0]
    assert any("╭─ WORN" in line and "╭─ BAG" in line for line in lines)
    assert any("╭─ IF TAKEN OFF" in line for line in lines)
    joined = "\n".join(lines)
    assert "♥ 30/44" in joined and "◆ 11/11" in joined and f"{CHOSEN} Main hand" in joined
    assert all(len(line) <= 80 for line in lines) and len(lines) <= 23


def test_gear_goes_compact_when_short() -> None:
    lines = gear_lines(a_view(), 12)
    joined = "\n".join(lines)
    assert "━ GEAR" in joined and "╭" not in joined and f"{CHOSEN} Main hand" in joined
