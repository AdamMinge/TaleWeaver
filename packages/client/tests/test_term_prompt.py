"""The play prompt: command suggestions, the live area, the status line."""

import asyncio

from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from prompt_toolkit.patch_stdout import patch_stdout
from taleweaver_client.term.prompt import PlayPrompt, status_text
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import StatusLine
from term_helpers import ENTER, term

THEME = Theme(DARK, color=True)
ROWS = [("/sheet [who]", "level, XP and every stat"), ("/stats [who]", "the five attributes")]


def completions(prompt: PlayPrompt, text: str) -> list[tuple[str, str]]:
    found = prompt.completer.get_completions(Document(text), CompleteEvent())
    return [(c.text, c.display_meta_text) for c in found]


def test_slash_lists_commands_with_their_help() -> None:
    with term() as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.set_commands(ROWS)
        listed = completions(prompt, "/")
    assert ("/sheet", "level, XP and every stat") in listed
    assert any(name == "/quit" for name, _ in listed) and not any(n == "/q" for n, _ in listed)
    assert completions(prompt, "hello") == []


def test_completions_narrow_as_you_type() -> None:
    with term() as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.set_commands(ROWS)
        assert [n for n, _ in completions(prompt, "/sh")] == ["/sheet"]
        assert completions(prompt, "/sheet Mi") == []  # arguments come with plan IC3


def test_live_area_is_capped_to_a_third() -> None:
    with term(rows=24) as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.live_start("I wait")
        prompt.live_feed("\n".join(f"line {i}" for i in range(50)))
        lines = prompt.live_lines(rows=24, columns=80)
    assert len(lines) == 8 and lines[0].startswith("▸ You  I wait") and lines[-1] == "line 49"
    with term(rows=24) as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.live_feed("x " * 200)  # one long paragraph wraps to the width
        assert all(len(line) <= 80 for line in prompt.live_lines(rows=24, columns=80))
        prompt.live_clear()
        assert prompt.live_lines(rows=24, columns=80) == []


def test_status_line_colours_low_hp() -> None:
    def status(hp: int) -> StatusLine:
        return StatusLine(
            hero="Mira",
            level=2,
            hp=hp,
            max_hp=40,
            mp=0,
            max_mp=10,
            coins=12,
            currency="gold",
            day=3,
            hour=19,
            place="Wendt",
        )

    ok, low, bad = (status_text(status(hp), THEME) for hp in (30, 15, 8))
    assert ok.plain == "♥ 30/40  ◆ 0/10  ● 12 gold  Mira L2 · Day 3, 19:00 · Wendt"
    assert status_text(status(30), THEME, "TEST").plain.endswith("Wendt · TEST")

    def hp_style(text) -> str:  # type: ignore[no-untyped-def]
        return next(
            str(s.style)
            for s in text.spans
            if "30/40" in text.plain[s.start : s.end]
            or "15/40" in text.plain[s.start : s.end]
            or "8/40" in text.plain[s.start : s.end]
        )

    assert hp_style(ok) == THEME.style("hp_ok") and hp_style(low) == THEME.style("hp_low")
    assert hp_style(bad) == THEME.style("hp_bad")


async def test_output_while_typing_keeps_the_line() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        asking = asyncio.create_task(prompt.ask())
        pipe.send_text("hello wor")
        await asyncio.sleep(0.05)
        with patch_stdout(raw=True):
            print("A story line arrives")
            await asyncio.sleep(0.05)
        pipe.send_text("ld" + ENTER)
        assert await asyncio.wait_for(asking, 2) == "hello world"


async def test_the_prompt_leaves_nothing_behind_when_a_line_is_sent() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.live_start("I wait")
        prompt.live_feed("Rain falls on the marsh road.")
        asking = asyncio.create_task(prompt.ask())
        pipe.send_text("/stats" + ENTER)
        assert await asyncio.wait_for(asking, 2) == "/stats"
        assert prompt.erases_when_done()


def test_live_panel_menu_and_status_fit_the_terminal() -> None:
    for rows in range(6, 61):
        with term(rows=rows) as (io, _, _, _):
            prompt = PlayPrompt(io, THEME)
            prompt.panel.open = True
            prompt.live_start("I wait")
            prompt.live_feed("\n".join(f"line {i}" for i in range(80)))
            for typed in ("", "/st"):
                live, panel, menu = prompt.budget(rows, typed)
                assert live + panel + menu + 2 <= rows, (rows, typed, live, panel, menu)
                lines = prompt.live_lines(rows, 80, typed)
                assert len(lines) == live
                if live > 1:  # the pending line, then the newest narration
                    assert lines[-1] == "line 79"
    with term(rows=24) as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        assert prompt.budget(24, "") == (0, 0, 0)  # nothing streaming, no panel
        prompt.live_start("I wait")
        assert prompt.budget(24, "hello") == (8, 0, 0)  # no menu space unless a command is typed
        assert prompt.budget(24, "/s")[2] == 8
        prompt.panel.open = True
        live, panel, menu = prompt.budget(24, "")
        assert live >= 3 and panel >= 5 and menu == 0


async def test_an_interrupted_line_keeps_what_was_typed() -> None:
    from taleweaver_client.term.prompt import INTERRUPTED

    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        asking = asyncio.create_task(prompt.ask())
        pipe.send_text("I draw my sw")
        await asyncio.sleep(0.05)
        prompt.interrupt()
        assert await asyncio.wait_for(asking, 2) is INTERRUPTED
        asking = asyncio.create_task(prompt.ask())
        await asyncio.sleep(0.02)
        pipe.send_text("ord" + ENTER)
        assert await asyncio.wait_for(asking, 2) == "I draw my sword"


def a_catalog():  # type: ignore[no-untyped-def]
    from taleweaver_protocol import ArgChoice, CatalogEntry, CommandCatalog

    members = [ArgChoice(value="Mira", note="L2"), ArgChoice(value="Odo", note="L1")]
    return CommandCatalog(
        commands=[
            CatalogEntry(name="sheet", usage="/sheet [who]", help="every stat", choices=members),
            CatalogEntry(
                name="train",
                usage="/train <skill> [on who]",
                help="spend a skill point",
                choices=[
                    ArgChoice(value="Melee", note="rank 2"),
                    ArgChoice(value="Melee (Fencing)"),
                ],
                on_who=True,
            ),
            CatalogEntry(
                name="look",
                usage="/look <thing>",
                help="a closer look",
                choices=[ArgChoice(value="Old Haske", note="person")],
            ),
            CatalogEntry(name="note", usage="/note <text>", help="a note"),
            CatalogEntry(name="inventory", usage="/inventory", help="bag"),
        ],
        members=["Mira", "Odo"],
    )


def test_arguments_complete_from_the_catalogue() -> None:
    with term() as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.set_catalog(a_catalog())
        assert completions(prompt, "/sheet o") == [("/sheet Odo", "L1")]
        assert [n for n, _ in completions(prompt, "/train mel")] == [
            "/train Melee",
            "/train Melee (Fencing)",
        ]
        assert ("/inventory", "bag") in completions(prompt, "/in")
        assert [n for n, _ in completions(prompt, "/inv ")] == []


def test_on_who_completes_members() -> None:
    with term() as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.set_catalog(a_catalog())
        assert [n for n, _ in completions(prompt, "/train Melee on ")] == [
            "/train Melee on Mira",
            "/train Melee on Odo",
        ]
        assert [n for n, _ in completions(prompt, "/train Melee on o")] == ["/train Melee on Odo"]


def test_free_text_commands_suggest_nothing_and_spaces_complete_whole() -> None:
    with term() as (io, _, _, _):
        prompt = PlayPrompt(io, THEME)
        prompt.set_catalog(a_catalog())
        assert completions(prompt, "/note sh") == []
        assert completions(prompt, "/look old") == [("/look Old Haske", "person")]
        assert completions(prompt, "/look old h") == [("/look Old Haske", "person")]


async def test_typing_straight_after_escape_is_not_swallowed() -> None:
    with term() as (io, pipe, _, _):
        prompt = PlayPrompt(io, THEME)
        asking = asyncio.create_task(prompt.ask())
        await asyncio.sleep(0.02)
        pipe.send_text("\t")  # open the panel
        await asyncio.sleep(0.05)
        pipe.send_text("\x1b")  # Esc closes it
        await asyncio.sleep(0.12)  # a quick typist
        pipe.send_text("/quit" + ENTER)
        assert await asyncio.wait_for(asking, 2) == "/quit"
