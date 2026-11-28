"""The small inline apps the launcher asks with: a list to choose from, a line to type, a
yes/no. Each is drawn under the story (never full screen) and erased when done."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import StringIO
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples, to_formatted_text
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from rich.console import Console
from rich.text import Text

from .io import TermIO

ESCAPE_SECONDS = 0.05  # how long a lone Esc waits to be sure it isn't a key's sequence
MIN_ROWS = 5
CURSOR = chr(0x276F) + " "  # a heavy right-pointing angle


@dataclass(frozen=True)
class Option:
    label: Text | str
    detail: Text | str = ""  # shown under the option while it is highlighted


def window(count: int, cursor: int, height: int) -> range:
    """The rows to draw so the cursor stays in view."""
    start = max(0, min(cursor - height // 2, count - height))
    return range(start, min(count, start + height))


def fragments(text: Text | str, extra: str = "") -> StyleAndTextTuples:
    """Rich text as prompt_toolkit's styled pieces (`extra` is added to every style)."""
    rich = text if isinstance(text, Text) else Text(text)
    buffer = StringIO()
    Console(file=buffer, force_terminal=True, color_system="truecolor", width=10_000).print(
        rich, end="", soft_wrap=True, highlight=False
    )
    pieces = to_formatted_text(ANSI(buffer.getvalue()))
    return [(f"{style} {extra}".strip(), part, *rest) for style, part, *rest in pieces]  # type: ignore[misc]


def _rows(io: TermIO) -> int:
    if io.output is None:
        from prompt_toolkit.output.defaults import create_output  # noqa: PLC0415

        return create_output().get_size().rows
    return io.output.get_size().rows


def _app(io: TermIO, render: Any, keys: KeyBindings) -> Application[Any]:
    app: Application[Any] = Application(
        layout=Layout(Window(FormattedTextControl(render), always_hide_cursor=True)),
        key_bindings=keys,
        full_screen=False,
        erase_when_done=True,
        input=io.input,
        output=io.output,
    )
    app.ttimeoutlen = ESCAPE_SECONDS
    return app


async def choose(  # noqa: PLR0913 - the list and how it is driven
    io: TermIO,
    title: str,
    options: Sequence[Option],
    *,
    keys: Mapping[str, str] | None = None,
    start: int = 0,
    hint: str = "",
) -> tuple[str, int] | None:
    """Enter: ("enter", index); a key of `keys`: (key, index); Esc, q or Ctrl+C: None."""
    extra = dict(keys or {})
    state = {"cursor": min(max(start, 0), max(len(options) - 1, 0))}
    height = max(MIN_ROWS, _rows(io) // 3)

    def render() -> StyleAndTextTuples:
        out: StyleAndTextTuples = [("bold", title + "\n")]
        cursor = state["cursor"]
        for i in window(len(options), cursor, height):
            here = i == cursor
            out.append(("bold" if here else "", CURSOR if here else "  "))
            out.extend(fragments(options[i].label, "reverse" if here else ""))
            out.append(("", "\n"))
            if here and options[i].detail:
                out.append(("", "    "))
                out.extend(fragments(options[i].detail, "#808080"))
                out.append(("", "\n"))
        shown = ["↑↓ move", "Enter choose", *(f"{k} {label}" for k, label in extra.items())]
        out.append(("#808080", " · ".join([*shown, "Esc back"] + ([hint] if hint else []))))
        return out

    kb = KeyBindings()

    def move(delta: int) -> None:
        if options:
            state["cursor"] = min(max(state["cursor"] + delta, 0), len(options) - 1)

    @kb.add("up")
    def _up(event: KeyPressEvent) -> None:
        move(-1)

    @kb.add("down")
    def _down(event: KeyPressEvent) -> None:
        move(1)

    @kb.add("pageup")
    def _page_up(event: KeyPressEvent) -> None:
        move(-height)

    @kb.add("pagedown")
    def _page_down(event: KeyPressEvent) -> None:
        move(height)

    @kb.add("home")
    def _home(event: KeyPressEvent) -> None:
        move(-len(options))

    @kb.add("end")
    def _end(event: KeyPressEvent) -> None:
        move(len(options))

    @kb.add("enter")
    def _enter(event: KeyPressEvent) -> None:
        event.app.exit(result=("enter", state["cursor"]) if options else None)

    for key in extra:

        @kb.add(key)
        def _extra(event: KeyPressEvent, key: str = key) -> None:
            event.app.exit(result=(key, state["cursor"]) if options else None)

    @kb.add("escape")
    @kb.add("q")
    @kb.add("c-c")
    def _back(event: KeyPressEvent) -> None:
        event.app.exit(result=None)

    result: tuple[str, int] | None = await _app(io, render, kb).run_async()
    return result


async def ask_line(
    io: TermIO, label: str, *, secret: bool = False, default: str = ""
) -> str | None:
    """One typed line; None on Esc, Ctrl+C or Ctrl+D."""
    kb = KeyBindings()

    @kb.add("escape")
    def _back(event: KeyPressEvent) -> None:
        event.app.exit(exception=EOFError)

    session: PromptSession[str] = PromptSession(
        input=io.input, output=io.output, key_bindings=kb, erase_when_done=secret
    )
    session.app.ttimeoutlen = ESCAPE_SECONDS
    try:
        return await session.prompt_async(f"{label}: ", is_password=secret, default=default)
    except (KeyboardInterrupt, EOFError):
        return None


async def confirm(io: TermIO, question: str) -> bool:
    """y: True; any other key: False."""
    kb = KeyBindings()

    @kb.add("<any>")
    def _answer(event: KeyPressEvent) -> None:
        event.app.exit(result=event.data.lower() == "y")

    def render() -> StyleAndTextTuples:
        return [("bold", question), ("#808080", " (y/N)")]

    result: bool = await _app(io, render, kb).run_async()
    return result
