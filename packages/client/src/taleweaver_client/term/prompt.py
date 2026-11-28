"""The play prompt: the live area (your pending line and the narration as it streams), the
input line with its command suggestions, and the status line under it."""

import re
import textwrap
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.styles import Style
from rich.text import Text
from taleweaver_protocol import StatusLine

from ..commands import local_help
from .io import TermIO
from .story import PLAYER
from .theme import Theme
from .widgets import fragments

ARROW = chr(0x276F) + " "  # the prompt's heavy angle
MIN_LIVE = 3
SEPARATOR = " · "
HINT = "/ commands"
_NAMES = re.compile(r"/([\w-]+)")


def status_text(status: StatusLine | None, theme: Theme, extra: str = "", title: str = "") -> Text:
    """`Mira L2 · HP 30/40 · MP 5/10 · 12 gold · Day 3, 19:00 · Wendt`, then any extra."""
    text = Text()
    if status is None:
        parts: list[tuple[str, str]] = [(title, "bold")] if title else []
    else:
        hp_style = (
            "hp_ok"
            if status.hp * 2 > status.max_hp
            else "hp_low"
            if status.hp * 4 > status.max_hp
            else "hp_bad"
        )
        parts = [
            (f"{status.hero} L{status.level}", "heading"),
            (f"HP {status.hp}/{status.max_hp}", hp_style),
            (f"MP {status.mp}/{status.max_mp}", "mp"),
            (f"{status.coins} {status.currency}", "gold"),
            (f"Day {status.day}, {status.hour:02d}:00", ""),
        ]
        if status.place:
            parts.append((status.place, ""))
    if extra:
        parts.append((extra, "warning"))
    for i, (part, style) in enumerate(parts):
        if i:
            text.append(SEPARATOR, style=theme.style("dim"))
        text.append(part, style=theme.style(style))
    return text


class SlashCompleter(Completer):
    """`/` and the start of a name: every matching command, with its help."""

    def __init__(self, rows: Callable[[], Sequence[tuple[str, str]]]) -> None:
        self._rows = rows

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        text = document.text_before_cursor
        if not text.startswith("/") or " " in text:
            return
        typed = text[1:].lower()
        seen: set[str] = set()
        for usage, help in self._rows():
            for name in _NAMES.findall(usage):
                if name in seen or not name.lower().startswith(typed):
                    continue
                seen.add(name)
                yield Completion(f"/{name}", start_position=-len(text), display_meta=help)


class PlayPrompt:
    def __init__(self, io: TermIO, theme: Theme) -> None:
        self._io, self._theme = io, theme
        self._status: StatusLine | None = None
        self._extra = ""
        self._pending: str | None = None
        self._live = ""
        self._server_rows: list[tuple[str, str]] = []
        self.completer = SlashCompleter(self._rows)
        self._session: PromptSession[str] = PromptSession(
            message=self._message,
            bottom_toolbar=self._toolbar,
            completer=self.completer,
            complete_while_typing=True,
            input=io.input,
            output=io.output,
            style=Style.from_dict({"bottom-toolbar": "noreverse"}),
        )

    # --- what play tells it ----------------------------------------------------------

    def set_status(self, status: StatusLine | None, extra: str = "") -> None:
        self._status, self._extra = status, extra
        self.invalidate()

    def live_start(self, action: str) -> None:
        self._pending, self._live = action, ""
        self.invalidate()

    def live_feed(self, text: str) -> None:
        self._live += text
        self.invalidate()

    def live_clear(self) -> None:
        self._pending, self._live = None, ""
        self.invalidate()

    def set_commands(self, rows: Sequence[tuple[str, str]]) -> None:
        self._server_rows = list(rows)

    def invalidate(self) -> None:
        app = self._session.app
        if app.is_running:
            app.invalidate()

    async def ask(self) -> str | None:
        """One line; None on Ctrl+D (Ctrl+C clears the line and asks again)."""
        while True:
            try:
                return await self._session.prompt_async()
            except KeyboardInterrupt:
                continue
            except EOFError:
                return None

    # --- drawing -------------------------------------------------------------------------

    def _rows(self) -> list[tuple[str, str]]:
        return [*self._server_rows, *local_help()]

    def live_lines(self, rows: int, columns: int) -> list[str]:
        """The live area: the pending line, then the narration's newest lines, wrapped to
        the width, at most a third of the terminal."""
        if self._pending is None and not self._live:
            return []
        lines = [PLAYER + self._pending] if self._pending is not None else []
        narration: list[str] = []
        for paragraph in self._live.split("\n"):
            narration += textwrap.wrap(paragraph, max(columns - 1, 10)) or [""]
        room = max(MIN_LIVE, rows // 3) - len(lines)
        return lines + narration[-room:] if room > 0 else lines

    def _size(self) -> Any:
        return self._session.app.output.get_size()

    def _message(self) -> StyleAndTextTuples:
        size = self._size()
        out: StyleAndTextTuples = []
        live = self.live_lines(size.rows, size.columns)
        player = f"{self._theme.style('player')} {self._theme.style('band')}".strip()
        for i, line in enumerate(live):
            mine = i == 0 and self._pending is not None
            style = player if mine else self._theme.style("narration")
            out.extend(fragments(Text(line, style=style)))
            out.append(("", "\n"))
        out.append(("bold", ARROW))
        return out

    def _toolbar(self) -> StyleAndTextTuples:
        line = status_text(self._status, self._theme, self._extra)
        line.append(f"   {HINT}", style=self._theme.style("dim"))
        return fragments(line)
