"""The inline screens' frame, and the camp and loot screens."""

import asyncio
from typing import Any

from taleweaver_client.term.screens.camp import CampScreen
from taleweaver_client.term.screens.loot import LootScreen
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import CampMember, CampView, LootItem, LootView
from term_helpers import DOWN, ENTER, ESC, term

THEME = Theme(DARK, color=False)
X = chr(0xD7)  # the multiplication sign
CAMP = CampView(
    members=[
        CampMember(
            id="hero",
            name="Mira",
            level=2,
            hp="30/44",
            mp="5/11",
            xp="40/100",
            points=2,
            down=False,
        ),
        CampMember(
            id="odo", name="Odo", level=1, hp="0/20", mp="0/0", xp="5/100", points=0, down=True
        ),
    ],
    when="Day 3, 18:00",
    place="Wendt",
    usable=[f"Potion {X}2"],
)
LOOT = LootView(
    items=[
        LootItem(name="Potion", count=2, rows=[("Use", "heal 10"), ("Price", "8")]),
        LootItem(name="Dagger", count=1, rows=[("Slot", "main hand")]),
    ],
    coins=5,
    currency="gold",
)


def text(screen, rows: int = 24, columns: int = 80) -> str:  # type: ignore[no-untyped-def]
    return "".join(part for _, part, *_ in screen.render(rows, columns))


async def run_with(screen, keys: str) -> object:  # type: ignore[no-untyped-def]
    task = asyncio.create_task(screen.run())
    await asyncio.sleep(0.02)
    screen._io.input.send_text(keys)
    return await asyncio.wait_for(task, 2)


def test_camp_rows() -> None:
    with term() as (io, _, _, _):
        shown = text(CampScreen(io, THEME, CAMP))
    assert "CAMP" in shown and "Day 3, 18:00 · Wendt" in shown
    assert "Mira" in shown and "L2" in shown and "30/44" in shown and "5/11" in shown
    assert "XP ▰" in shown and "40/100" in shown and "● 2 points" in shown
    assert "✝ Odo" in shown and "down" in shown and f"Usable: Potion {X}2" in shown
    assert "g gear" in shown and "r rest" in shown


async def test_camp_keys_hand_back_choices() -> None:
    with term() as (io, _, _, _):
        assert await run_with(CampScreen(io, THEME, CAMP), DOWN + "g") == ("gear", "odo")
    with term() as (io, _, _, _):
        assert await run_with(CampScreen(io, THEME, CAMP), "l") == ("levelup", "hero")
    with term() as (io, _, _, _):
        assert await run_with(CampScreen(io, THEME, CAMP), "r") == ("rest", "")
    with term() as (io, _, _, _):
        assert await run_with(CampScreen(io, THEME, CAMP), ESC) is None


def test_loot_lists_items_and_coin() -> None:
    with term() as (io, _, _, _):
        shown = text(LootScreen(io, THEME, LOOT))
    assert "VICTORY" in shown and "+ 5 gold" in shown and f"+ Potion {X}2" in shown
    assert "Use    heal 10" in shown and "+ Dagger" in shown and f"Dagger {X}" not in shown
    assert "⏎ continue" in shown and "g gear" in shown


async def test_loot_closes_and_g_asks_for_gear() -> None:
    with term() as (io, _, _, _):
        assert await run_with(LootScreen(io, THEME, LOOT), ENTER) is None
    with term() as (io, _, _, _):
        assert await run_with(LootScreen(io, THEME, LOOT), "g") == "gear"


def test_a_screen_fits_the_terminal() -> None:
    many = LootView(
        items=[LootItem(name=f"Item {i}", count=1, rows=[("Use", "x")]) for i in range(30)],
        coins=0,
        currency="gold",
    )
    with term(rows=12) as (io, _, _, _):
        shown = text(LootScreen(io, THEME, many), rows=12)
    assert len(shown.rstrip("\n").split("\n")) <= 11


async def test_waiting_ignores_sending_keys_and_a_view_clears_it() -> None:
    with term() as (io, _, _, _):
        camp = CampScreen(io, THEME, CAMP)
        camp.set_waiting("Reconnecting…")
        assert "Reconnecting…" in text(camp)
        task = asyncio.create_task(camp.run())
        await asyncio.sleep(0.02)
        io.input.send_text("g")  # ignored while waiting
        await asyncio.sleep(0.05)
        assert not task.done()
        camp.update_view(CAMP)
        assert not camp.waiting and "Reconnecting" not in text(camp)
        io.input.send_text("r")
        assert await asyncio.wait_for(task, 2) == ("rest", "")


def test_the_status_line_is_drawn_last() -> None:
    from rich.text import Text as RichText

    with term(rows=12) as (io, _, _, _):
        camp = CampScreen(io, THEME, CAMP)
        camp.status_line = lambda: RichText("Mira L2 · HP 30/44")
        shown = text(camp, rows=12)
    lines = shown.rstrip("\n").split("\n")
    assert lines[-1] == "Mira L2 · HP 30/44" and len(lines) <= 12


def test_screens_have_no_title_rule_and_bold_keys() -> None:
    from prompt_toolkit.key_binding import KeyBindings
    from rich.text import Text
    from taleweaver_client.term.frame import keys
    from taleweaver_client.term.screens.base import InlineScreen

    class Plain(InlineScreen):
        kind = "plain"

        def title(self) -> str:
            return "Plain"

        def hint(self) -> Text:
            return keys([("Esc", "close")], self._theme)

        def body(self, room: int, columns: int) -> list[Text]:
            return [Text("body")]

        def bind(self, kb: KeyBindings) -> None:
            pass

    colored = Theme(DARK)
    with term() as (io, _, _, _):
        screen = Plain(io, colored)
        drawn = screen.render(24, 80)
        screen.show_error("That didn't work.")
        failed = screen.render(24, 80)
        screen.show_done("Saved.")
        done = screen.render(24, 80)
    text = "".join(part for _, part, *_ in drawn)
    assert text.startswith("body") and "── Plain" not in text

    def styled(pieces: Any, mark: str) -> str:  # the characters drawn with this style
        return "".join(part for style, part, *_ in pieces if mark in style)

    assert styled(drawn, "bold") == "Esc"
    assert styled(failed, DARK.red) == "That didn't work."
    assert styled(done, DARK.green) == "Saved."


# --- the framed look (plan 12) ---------------------------------------------------------------


def test_camp_draws_bars_and_points() -> None:
    from taleweaver_client.term.frame import CHOSEN

    with term() as (io, _, _, _):
        lines = text(CampScreen(io, THEME, CAMP)).rstrip("\n").split("\n")
    assert lines[0].startswith("╭─ CAMP") and lines[0].endswith("Day 3, 18:00 · Wendt ─╮")
    mira = next(line for line in lines if "Mira" in line)
    assert mira.startswith(f"│ {CHOSEN} Mira") and "♥ ▰" in mira and "◆ ▰" in mira
    assert all(len(line) <= 80 for line in lines)


def test_loot_draws_a_victory_box() -> None:
    with term() as (io, _, _, _):
        lines = text(LootScreen(io, THEME, LOOT)).rstrip("\n").split("\n")
    assert lines[0].startswith("╭─ VICTORY") and lines[-2].startswith("╰")


# --- the form screens' shared machinery (plan 14) --------------------------------------------


class _Bare:
    """A minimal screen to test the base's helpers on."""

    @staticmethod
    def make(io: Any) -> Any:
        from prompt_toolkit.key_binding import KeyBindings
        from rich.text import Text
        from taleweaver_client.term.screens.base import InlineScreen

        class Bare(InlineScreen):
            def title(self) -> str:
                return "BARE"

            def hint(self) -> str:
                return ""

            def body(self, room: int, columns: int) -> list[Text]:
                return []

            def bind(self, kb: KeyBindings) -> None:
                pass

        return Bare(io, THEME)


async def test_dispatch_ignores_a_second_request_and_keeps_the_task() -> None:
    started: list[int] = []
    gate = asyncio.Event()

    async def request(n: int) -> None:
        started.append(n)
        await gate.wait()

    with term() as (io, _, _, _):
        screen = _Bare.make(io)
        assert screen.dispatch(lambda: request(1)) is True
        assert screen.dispatch(lambda: request(2)) is False  # one request in flight
        await asyncio.sleep(0)
        assert started == [1] and screen.waiting and len(screen._tasks) == 1
        gate.set()
        await asyncio.sleep(0.01)
        assert not screen._tasks  # the finished task is let go


def test_confirm_leave_asks_once() -> None:
    with term() as (io, _, _, _):
        screen = _Bare.make(io)
        assert screen.confirm_leave(False, "Leave?") is True  # nothing unsaved
        assert screen.confirm_leave(True, "Leave?") is False and screen.notice == "Leave?"
        assert screen.confirm_leave(True, "Leave?") is True


def test_columns_keep_the_cursor_on_the_same_item() -> None:
    from taleweaver_client.term.screens.columns import Columns

    data = {"left": ["a", "b", "c"], "right": ["x"]}
    cols: Columns[str, str] = Columns(("left", "right"), lambda c: data[c], lambda item: item)
    cols.move(2)
    assert cols.current() == "c"
    held = cols.remember()
    data["left"] = ["z", "c", "a"]  # the server's new view, in another order
    cols.keep(held)
    assert cols.current() == "c"
    data["left"] = ["a"]  # the item is gone: clamped
    cols.keep(cols.remember())
    assert cols.current() == "a"
    cols.switch()
    assert cols.focus == "right" and cols.current() == "x"
    cols.move(1)
    assert cols.current() == "x"  # wraps within one item


def test_camp_fits_long_names_and_draws_an_xp_bar() -> None:
    long = CampView(
        members=[
            CampMember(
                id="a",
                name="Bertholdt von Ostermark-Ulm",
                level=3,
                hp="30/44",
                mp="5/11",
                xp="140/300",
                points=3,
                down=False,
            ),
            CampMember(
                id="b", name="Hal", level=1, hp="0/20", mp="0/0", xp="5/100", points=0, down=True
            ),
        ],
        when="Day 3, 18:00",
        place="Wendt",
        usable=[],
    )
    with term() as (io, _, _, _):
        lines = text(CampScreen(io, THEME, long)).rstrip("\n").split("\n")
    first = next(line for line in lines if "Bertholdt" in line)
    assert "● 3 points" in first and all(len(line) <= 80 for line in lines)
    assert first.count("▰") + first.count("▱") == 13  # HP, MP and XP bars
    down = next(line for line in lines if "Hal" in line)
    assert down.index("Hal") == first.index("Bertholdt")  # the fallen line up with the rest


def test_camp_rows_fit_with_late_game_numbers() -> None:
    late = CampView(
        members=[
            CampMember(
                id="a",
                name="Bertholdtx",
                level=12,
                hp="104/128",
                mp="12/20",
                xp="2150/3000",
                points=12,
                down=False,
            ),
        ],
        when="",
        place="",
        usable=[],
    )
    with term() as (io, _, _, _):
        lines = text(CampScreen(io, THEME, late)).rstrip("\n").split("\n")
    row = next(line for line in lines if "2150/3000" in line)
    assert "● 12 points" in row and all(len(line) <= 80 for line in lines)


def test_camp_measures_wide_names_in_cells() -> None:
    wide = CampView(
        members=[
            CampMember(
                id="a",
                name="龍龍龍龍",
                level=2,
                hp="30/44",
                mp="5/11",
                xp="40/200",
                points=0,
                down=False,
            )
        ],
        when="",
        place="",
        usable=[],
    )
    with term() as (io, _, _, _):
        drawn = text(CampScreen(io, THEME, wide))
    assert "龍龍龍龍" in drawn  # 8 cells: under the 10-cell column, so not cut
