"""What every mechanic screen shares: a small inline app drawn under the story (never full
screen, erased when done), a title rule, the body, a notice and a key hint, all within the
terminal's height. While a request is out the screen waits: keys that would send are
ignored until the next view (or an error) arrives."""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from rich.text import Text

from ..frame import CHOSEN
from ..io import TermIO
from ..theme import Theme
from ..widgets import ESCAPE_SECONDS, fragments


class InlineScreen(ABC):
    kind: ClassVar[str] = ""

    def __init__(self, io: TermIO, theme: Theme) -> None:
        self._io, self._theme = io, theme
        self.waiting = False
        self.notice = ""
        self._tasks: set[asyncio.Future[None]] = set()  # requests in flight, kept referenced
        self._confirm_leave = False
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

    # --- what the form screens share -------------------------------------------------------

    def dispatch(self, start: Callable[[], Awaitable[None]], waiting: str = "…") -> bool:
        """Send one request: ignored while another is in flight (False); otherwise the
        screen waits until the next view or an error, and the task is kept referenced."""
        if self.waiting:
            return False
        self._confirm_leave = False
        self.set_waiting(waiting)
        task = asyncio.ensure_future(start())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    def mark(self, here: bool) -> Text:
        """The chosen row's mark, or the blank it would take."""
        return Text(CHOSEN + " " if here else "  ", style=self.style("chosen"))

    def confirm_leave(self, unsaved: bool, notice: str) -> bool:
        """Esc with unsaved work asks first (False, with the notice); a second Esc leaves."""
        if unsaved and not self._confirm_leave:
            self._confirm_leave = True
            self.notice = notice
            return False
        return True

    @staticmethod
    def next_member(members: list[tuple[str, str]], current: str, step: int) -> str | None:
        """The member `step` away from `current` (round the party); None alone."""
        ids = [id for id, _ in members]
        if len(ids) < 2:  # noqa: PLR2004 - someone else to switch to
            return None
        here = ids.index(current) if current in ids else 0
        return ids[(here + step) % len(ids)]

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

    def render(self, rows: int, columns: int) -> StyleAndTextTuples:
        fixed = 1 + (1 if self.notice else 0)  # the hint, and the notice
        room = max(0, rows - 1 - fixed)  # one row stays for the status line
        # each screen's header box carries its title; never the last column: no wrap
        lines = list(self.body(room, columns - 1)[:room])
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
