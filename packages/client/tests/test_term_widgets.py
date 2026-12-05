"""The inline widgets, driven by keys through prompt_toolkit's pipe input."""

import asyncio

from taleweaver_client.term.widgets import Option, ask_line, choose, confirm, window
from term_helpers import DOWN, ENTER, ESC, term


async def test_choose_moves_and_picks() -> None:
    with term() as (io, pipe, drawn, _):
        pipe.send_text(DOWN + DOWN + ENTER)
        picked = await choose(io, "Your games", [Option("a"), Option("b"), Option("c")])
    assert picked == ("enter", 2)
    assert "Your games" in drawn.getvalue()


async def test_choose_extra_keys_and_escape() -> None:
    with term() as (io, pipe, drawn, _):
        pipe.send_text(DOWN + "a")
        picked = await choose(io, "Games", [Option("a"), Option("b")], keys={"a": "archive"})
    assert picked == ("a", 1)
    assert "a archive" in drawn.getvalue()
    with term() as (io, pipe, _, _):
        pipe.send_text(ESC)
        assert await choose(io, "Games", [Option("a")]) is None


async def test_choose_shows_the_highlighted_detail() -> None:
    with term() as (io, pipe, drawn, _):
        pipe.send_text(ENTER)  # keys sent at once are handled before a redraw: start there
        options = [Option("Soldier", "might 4"), Option("Scout", "agility 4")]
        assert await choose(io, "Class", options, start=1) == ("enter", 1)
    assert "agility 4" in drawn.getvalue() and "might 4" not in drawn.getvalue()


def test_window_keeps_the_cursor_in_view() -> None:
    assert window(30, 0, 8) == range(0, 8)
    assert window(30, 29, 8) == range(22, 30)
    assert window(30, 15, 8) == range(8, 16) or 15 in window(30, 15, 8)
    assert window(3, 2, 8) == range(0, 3)


async def test_ask_line_secret_never_echoes() -> None:
    with term() as (io, pipe, drawn, _):
        pipe.send_text("hunter2-very-secret" + ENTER)
        typed = await ask_line(io, "Password", secret=True)
    assert typed == "hunter2-very-secret"
    assert "hunter2" not in drawn.getvalue()


async def test_ask_line_escape_and_default() -> None:
    with term() as (io, pipe, _, _):
        pipe.send_text(ENTER)
        assert await ask_line(io, "Server", default="tw.example") == "tw.example"
    with term() as (io, pipe, _, _):
        pipe.send_text("\x04")  # Ctrl+D on an empty line
        assert await ask_line(io, "Server") is None


async def test_confirm_is_yes_only_on_y() -> None:
    for key, expected in (("y", True), ("n", False), (ENTER, False)):
        with term() as (io, pipe, _, _):
            pipe.send_text(key)
            assert await confirm(io, "Archive it?") is expected


async def test_the_options_form_keys() -> None:
    from taleweaver_client.term.widgets import game_options
    from taleweaver_protocol import GameOptionsInfo

    left, backspace, space = "\x1b[D", "\x7f", " "
    with term() as (io, pipe, drawn, _):
        pipe.send_text(
            DOWN
            + space
            + DOWN
            + left
            + DOWN
            + space
            + "\x1b[A" * 3
            + backspace * 7
            + "Polski"
            + ENTER
        )
        chosen = await game_options(io, GameOptionsInfo())
    assert chosen == GameOptionsInfo(
        narration_language="Polski", suggestions=False, rolls="few", permadeath=True
    )
    assert "Language" in drawn.getvalue() and "Permadeath" in drawn.getvalue()
    with term() as (io, pipe, _, _):
        pipe.send_text(ENTER)
        assert await game_options(io, GameOptionsInfo()) == GameOptionsInfo()
    with term() as (io, pipe, _, _):
        pipe.send_text(ESC)
        assert await game_options(io, GameOptionsInfo()) is None


async def test_the_language_must_be_two_to_thirty_characters() -> None:
    from taleweaver_client.term.widgets import game_options
    from taleweaver_protocol import GameOptionsInfo

    with term() as (io, pipe, _, _):
        pipe.send_text("\x7f" * 7 + "X" + ENTER + "y" + ENTER)  # "X" is refused, "Xy" taken
        chosen = await game_options(io, GameOptionsInfo())
    assert chosen is not None and chosen.narration_language == "Xy"


async def test_space_cycles_the_rolls_and_a_full_language_says_so() -> None:
    from taleweaver_client.term.widgets import game_options
    from taleweaver_protocol import GameOptionsInfo

    with term() as (io, pipe, _, _):
        pipe.send_text(DOWN + DOWN + " " + " " + ENTER)  # normal → many → few
        chosen = await game_options(io, GameOptionsInfo())
    assert chosen is not None and chosen.rolls == "few"
    full = "The language is 30 characters at most."
    with term() as (io, pipe, drawn, _):
        asking = asyncio.create_task(game_options(io, GameOptionsInfo()))
        pipe.send_text("\x7f" * 7 + "x" * 31)
        for _ in range(200):  # keys sent at once are drawn once: wait for the notice
            if full in drawn.getvalue():
                break
            await asyncio.sleep(0.01)
        pipe.send_text(ENTER)
        chosen = await asking
    assert chosen is not None and chosen.narration_language == "x" * 30
    assert full in drawn.getvalue()


def test_option_notices_clear_on_the_next_key() -> None:
    from taleweaver_client.term.widgets import LANGUAGE_FULL, OptionsForm
    from taleweaver_protocol import GameOptionsInfo

    form = OptionsForm(GameOptionsInfo())
    for _ in range(7):
        form.backspace()
    for _ in range(31):
        form.type("x")
    assert form.notice == LANGUAGE_FULL and form.language == "x" * 30
    form.backspace()  # the next key: the notice goes
    assert form.notice == ""
    form.language = "x"
    assert form.accept() is None and form.notice  # too short: says so
    form.move(1)
    assert form.notice == ""
