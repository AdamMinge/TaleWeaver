"""The tab panel under the prompt: its keys, what it fetches, how it is drawn."""

import asyncio
from pathlib import Path

from taleweaver_client.term.panel import TabPanel
from taleweaver_client.term.prompt import PlayPrompt
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import Command, Panel, TurnDone
from term_helpers import ENTER, ESC, TAB, term, until
from term_play_helpers import Table, connected

THEME = Theme(DARK, color=False)
SHIFT_TAB, PAGE_DOWN, LEFT, RIGHT = "\x1b[Z", "\x1b[6~", "\x1b[D", "\x1b[C"
F3, ALT_3 = "\x1bOR", "\x1b3"


def stats(rows: int = 3, member: str = "") -> Panel:
    return Panel(
        panel="stats",
        title=f"Stats {member}".strip(),
        rows=[(f"row {i}", str(i)) for i in range(rows)],
    )


def text_of(fragments: list[tuple[str, str]]) -> str:
    return "".join(part for _, part, *_ in fragments)


async def keys(sent: str, prompt: PlayPrompt, pipe) -> list[tuple[str, str]]:  # type: ignore[no-untyped-def]
    fetched: list[tuple[str, str]] = []
    prompt.on_fetch = lambda tab, member: fetched.append((tab, member))
    asking = asyncio.create_task(prompt.ask())
    pipe.send_text(sent)
    await asyncio.sleep(0.05)
    pipe.send_text(ENTER)
    await asyncio.wait_for(asking, 2)
    return fetched


# --- the panel's own state ----------------------------------------------------------------


def test_keep_and_draw_the_current_tab() -> None:
    panel = TabPanel()
    panel.open = True
    assert panel.keep(stats()) is True
    assert panel.keep(Panel(panel="notes", title="Notes", rows=[])) is False
    drawn = text_of(panel.fragments(24, 80, THEME))
    assert "Stats" in drawn and "Skills" in drawn and "row 2  2" in drawn


def test_the_panel_shrinks_on_a_small_terminal() -> None:
    panel = TabPanel()
    panel.open = True
    panel.keep(stats(rows=40))
    lines = text_of(panel.fragments(16, 80, THEME)).rstrip("\n").split("\n")
    assert len(lines) <= 5
    panel.scroll_by(100)
    assert "row 39" in text_of(panel.fragments(16, 80, THEME))


def test_members_cycle_and_the_hero_is_blank() -> None:
    panel = TabPanel()
    panel.members = ["Mira", "Odo"]
    panel.step_member(1)
    assert panel.member == "Odo"
    panel.step_member(1)
    assert panel.member == ""


# --- its keys, through the real prompt ----------------------------------------------------


async def test_tab_on_an_empty_line_opens_the_panel_and_fetches_the_tab() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        fetched = await keys(TAB, prompt, pipe)
    assert fetched == [("stats", "")]


async def test_tab_and_shift_tab_switch_tabs() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        fetched = await keys(TAB + TAB + TAB + SHIFT_TAB, prompt, pipe)
    assert fetched == [("stats", ""), ("skills", ""), ("abilities", ""), ("skills", "")]


async def test_alt_and_function_keys_open_a_tab() -> None:
    for key in (ALT_3, F3):
        with term() as (io, pipe, _, _):
            prompt = PlayPrompt(io, THEME)
            fetched = await keys(key, prompt, pipe)
        assert fetched == [("abilities", "")], key


async def test_left_right_switch_member() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.panel.members = ["Mira", "Odo"]
        fetched = await keys(TAB + RIGHT, prompt, pipe)
    assert fetched == [("stats", ""), ("stats", "Odo")]


async def test_up_down_and_page_keys_scroll_only_on_an_empty_line() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.panel.keep(stats(rows=40))
        await keys(TAB + PAGE_DOWN + "\x1b[B", prompt, pipe)
        assert prompt.panel.scroll > 1
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.panel.keep(stats(rows=40))
        fetched: list[tuple[str, str]] = []
        prompt.on_fetch = lambda tab, member: fetched.append((tab, member))
        asking = asyncio.create_task(prompt.ask())
        pipe.send_text(TAB + "go" + "\x1b[B")
        await asyncio.sleep(0.05)
        assert prompt.panel.scroll == 0  # typing: ↓ is the line's, not the panel's
        pipe.send_text(ENTER)
        assert await asyncio.wait_for(asking, 2) == "go"


async def test_escape_and_sending_a_line_close_it() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        await keys(TAB + ESC, prompt, pipe)
        assert not prompt.panel.open
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        await keys(TAB, prompt, pipe)  # then Enter sends the (empty) line
        assert not prompt.panel.open


# --- what play fetches ---------------------------------------------------------------------


async def test_play_fetches_tabs_quietly_and_draws_them_in_the_panel(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.on_fetch is not None and t.prompt.status is not None)
    t.prompt.panel.open = True
    t.prompt.on_fetch("gear", "")
    await until(lambda: Command(name="worn") in conn.sent, "the gear tab's /worn")
    assert Command(name="party") in conn.sent  # members, the first time
    conn.queue.put_nowait(
        Panel(panel="party", title="Party", rows=[("Mira L2", "HP"), ("Odo L1", "HP")])
    )
    conn.queue.put_nowait(Panel(panel="gear", title="Gear", rows=[("Main hand", "Sword")]))
    await until(lambda: "gear" in t.prompt.panel.panels)
    assert t.prompt.panel.members == ["Mira", "Odo"]
    assert "Sword" not in t.story() and "Party" not in t.story()
    t.prompt.on_fetch("stats", "Odo")
    await until(lambda: Command(name="stats", args=["Odo"]) in conn.sent)
    t.prompt.on_fetch("inventory", "Odo")  # not a member's tab: no name sent
    await until(lambda: Command(name="inventory") in conn.sent)
    await t.leave()


async def test_the_open_tab_refreshes_after_a_turn(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    t.prompt.panel.open = True
    t.prompt.panel.tab = "inventory"
    before = len([m for m in conn.sent if m == Command(name="inventory")])
    conn.queue.put_nowait(TurnDone())
    await until(lambda: len([m for m in conn.sent if m == Command(name="inventory")]) > before)
    conn.queue.put_nowait(Panel(panel="inventory", title="Inventory", rows=[("Potion", "2")]))
    await until(lambda: "inventory" in t.prompt.panel.panels)
    assert "Potion" not in t.story()
    await t.leave()


async def test_a_tab_the_player_asks_for_prints_and_is_kept(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("/stats")
    conn.queue.put_nowait(stats())
    await until(lambda: "row 1" in t.story())
    assert "stats" in t.prompt.panel.panels
    await t.leave()


def test_without_colour_the_current_tab_is_bracketed() -> None:
    panel = TabPanel()
    panel.open = True
    panel.keep(stats())
    drawn = text_of(panel.fragments(24, 80, THEME))  # THEME has colours off
    assert "[Stats]" in drawn and "[Skills]" not in drawn
