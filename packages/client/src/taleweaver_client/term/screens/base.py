"""What every mechanic screen shares: a small inline app drawn under the story (never full
screen, erased when done), a title rule, the body, a notice and a key hint, all within the
terminal's height. While a request is out the screen waits: keys that would send are
ignored until the next view (or an error) arrives."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any, ClassVar

from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from rich.text import Text

from ..io import TermIO
from ..theme import Theme
from ..widgets import ESCAPE_SECONDS, fragments

RULE = "─"
WIDE = 76  # from this width a screen puts its panels side by side


class InlineScreen(ABC):
    kind: ClassVar[str] = ""
    framed: ClassVar[bool] = False  # draws its own header box; else the old title rule

    def __init__(self, io: TermIO, theme: Theme) -> None:
        self._io, self._theme = io, theme
        self.waiting = False
        self.notice = ""
        self.notice_style = "error"  # "good" for a done line
        self._app: Application[Any] | None = None
        self._closed = False
        self._result: Any = None
        self.status_line: Callable[[], Text] | None = None  # drawn in the last row

    # --- what a screen provides ----------------------------------------------------------

    @abstractmethod
    def title(self) -> str: ...

    @abstractmethod
    def hint(self) -> Text | str: ...

    @abstractmethod
    def body(self, room: int, columns: int) -> list[Text]:
        """At most `room` lines of the screen's content."""

    @abstractmethod
    def bind(self, kb: KeyBindings) -> None: ...

    # --- what play tells it ----------------------------------------------------------------

    def update_view(self, view: Any) -> None:
        self.view = view
        self.waiting, self.notice = False, ""
        self.invalidate()

    def show_error(self, text: str) -> None:
        self.waiting, self.notice, self.notice_style = False, text, "error"
        self.invalidate()

    def show_done(self, text: str) -> None:
        """A green line above the hints: the last thing that worked."""
        self.waiting, self.notice, self.notice_style = False, text, "good"
        self.invalidate()

    def set_waiting(self, text: str) -> None:
        self.waiting, self.notice = True, text
        self.invalidate()

    def invalidate(self) -> None:
        if self._app is not None and self._app.is_running:
            self._app.invalidate()

    def close(self, result: Any = None) -> None:
        self._closed, self._result = True, result
        if self._app is not None and self._app.is_running:
            self._app.exit(result=result)

    # --- drawing and running ----------------------------------------------------------------

    def style(self, name: str) -> str:
        return self._theme.style(name)

    def rule(self, columns: int) -> Text:
        head = f"{RULE * 2} {self.title()} "
        line = Text(head, style=self.style("title"))
        line.append(RULE * max(0, columns - len(head)), style=self.style("rule"))
        return line

    def render(self, rows: int, columns: int) -> StyleAndTextTuples:
        fixed = (0 if self.framed else 1) + 1 + (1 if self.notice else 0)  # rule, hint, notice
        room = max(0, rows - 1 - fixed)  # one row stays for the status line
        lines = [] if self.framed else [self.rule(columns)]  # a framed screen's box is its title
        width = columns - 1 if self.framed else columns  # never the last column: no wrap
        lines += self.body(room, width)[:room]
        if self.notice:
            style = self.notice_style if self.notice_style != "error" or not self.waiting else "dim"
            lines.append(Text(self.notice, style=self.style(style)))
        hint = self.hint()
        lines.append(hint if isinstance(hint, Text) else Text(hint, style=self.style("dim")))
        if self.status_line is not None:
            lines.append(self.status_line())
        out: StyleAndTextTuples = []
        for i, line in enumerate(lines):
            if i:
                out.append(("", "\n"))
            line.truncate(max(columns - 1, 10))
            out.extend(fragments(line))
        return out

    def _size(self) -> tuple[int, int]:
        app = self._app
        if app is None:
            return 24, 80
        size = app.output.get_size()
        return size.rows, size.columns

    async def run(self) -> Any:
        if self._closed:
            return self._result
        kb = KeyBindings()
        self.bind(kb)
        self._app = Application(
            layout=Layout(
                Window(
                    FormattedTextControl(lambda: self.render(*self._size())),
                    always_hide_cursor=True,
                )
            ),
            key_bindings=kb,
            full_screen=False,
            erase_when_done=True,
            input=self._io.input,
            output=self._io.output,
        )
        self._app.ttimeoutlen = ESCAPE_SECONDS
        return await self._app.run_async()


def labelled(rows: list[tuple[str, str]], indent: str = "  ") -> list[Text]:
    """`label  value` rows, labels padded to the widest; a row with no value is a heading."""
    width = max((len(label) for label, value in rows if value), default=0)
    out = []
    for label, value in rows:
        if not value:
            out.append(Text(f"{indent}{label}", style="bold"))
        else:
            out.append(Text(f"{indent}{label.ljust(width)}  {value}"))
    return out


def beside(left: list[Text], right: list[Text], columns: int) -> list[Text]:
    """Two blocks side by side, each half the width."""
    half = (columns - 2) // 2
    rows = []
    for i in range(max(len(left), len(right))):
        cell = left[i].copy() if i < len(left) else Text()
        cell.truncate(half, pad=True)
        rows.append(Text.assemble(cell, "  ", right[i] if i < len(right) else Text()))
    return rows


def windowed(rows: list[Text], cursor: int, height: int) -> list[Text]:
    """The rows to draw so the cursor stays in view, at most `height` of them."""
    from ..widgets import window  # noqa: PLC0415 - widgets imports nothing from here

    return [rows[i] for i in window(len(rows), cursor, max(height, 1))] if rows else []
