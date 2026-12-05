"""The play prompt: the live area (your pending line and the narration as it streams), the
input line with its command suggestions, and the status line under it."""

import re
import textwrap
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.styles import Style
from rich.text import Text
from taleweaver_protocol import CatalogEntry, CommandCatalog, StatusLine

from ..commands import local_help
from ..tabs import TABS
from .io import TermIO
from .panel import TabPanel
from .story import PLAYER
from .theme import Theme
from .widgets import ESCAPE_SECONDS, fragments

ARROW = chr(0x276F) + " "  # the prompt's heavy angle
MIN_LIVE = 3
INTERRUPTED = "\x00interrupted"  # ask()'s answer when a screen took the terminal
MENU_ROWS = 8  # room for the suggestions dropdown while a command is typed
FIXED_ROWS = 2  # the input line and the status line
SEPARATOR = " · "
HINT = "/ commands · Tab panel"
HINT_OPEN = "Esc close · Tab/Shift+Tab tabs · ↑↓ scroll · ←→ member"
_NAMES = re.compile(r"/([\w-]+)")


def status_text(status: StatusLine | None, theme: Theme, extra: str = "", title: str = "") -> Text:
    """`♥ 30/44  ◆ 5/11  ● 12 gold  Mira L2 · Day 3, 19:00 · Wendt`, then any extra."""
    text = Text()
    if status is None:
        if title:
            text.append(title, style=theme.style("heading"))
    else:
        hp = theme.hp_style(status.hp, status.max_hp)
        text.append(f"♥ {status.hp}/{status.max_hp}", style=hp)
        text.append(f"  ◆ {status.mp}/{status.max_mp}", style=theme.style("mp"))
        text.append(f"  ● {status.coins} {status.currency}", style=theme.style("gold"))
        where = [f"{status.hero} L{status.level}", f"Day {status.day}, {status.hour:02d}:00"]
        where += [status.place] if status.place else []
        text.append("  " + SEPARATOR.join(where), style=theme.style("dim"))
    if extra:
        text.append(SEPARATOR if text.plain else "", style=theme.style("dim"))
        text.append(extra, style=theme.style("warning"))
    return text


class SlashCompleter(Completer):
    """`/` and the start of a name: every matching command, with its help; after the name,
    the values that fit its argument now (from the server's catalogue); after ` on `, the
    party's members for the commands that take one."""

    def __init__(
        self,
        rows: Callable[[], Sequence[tuple[str, str]]],
        catalog: Callable[[], CommandCatalog | None] = lambda: None,
    ) -> None:
        self._rows, self._catalog = rows, catalog

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        if " " in text:
            yield from self._arguments(text)
            return
        yield from self._names(text)

    def _entry(self, name: str) -> CatalogEntry | None:
        catalog = self._catalog()
        if catalog is None:
            return None
        key = name.lower()
        return next((e for e in catalog.commands if key == e.name), None)

    def _arguments(self, text: str) -> Iterable[Completion]:
        name, _, typed = text[1:].partition(" ")
        entry = self._entry(name)
        catalog = self._catalog()
        if entry is None or catalog is None:
            return
        head = f"/{name} "
        if entry.on_who and " on " in typed:
            thing, _, who = typed.partition(" on ")
            for member in catalog.members:
                if member.lower().startswith(who.lower()):
                    yield Completion(f"{head}{thing} on {member}", start_position=-len(text))
            return
        for choice in entry.choices:
            if choice.value.lower().startswith(typed.lower()):
                yield Completion(
                    head + choice.value,
                    start_position=-len(text),
                    display=choice.value,
                    display_meta=choice.note,
                )

    def _names(self, text: str) -> Iterable[Completion]:
        typed = text[1:].lower()
        seen: set[str] = set()
        for usage, help in self._rows():
            for name in _NAMES.findall(usage):
                if name in seen or not name.lower().startswith(typed):
                    continue
                seen.add(name)
                yield Completion(f"/{name}", start_position=-len(text), display_meta=help)


class _Session(PromptSession[str]):
    """A prompt whose dropdown reserve is asked for at every draw (room for the menu only
    while a command is being typed, within the terminal's budget)."""

    reserve: Callable[[], int] = staticmethod(lambda: 0)

    @property
    def reserve_space_for_menu(self) -> int:
        return self.reserve()

    @reserve_space_for_menu.setter
    def reserve_space_for_menu(self, value: int) -> None:
        pass  # always computed


class PlayPrompt:
    def __init__(self, io: TermIO, theme: Theme) -> None:
        self._io, self._theme = io, theme
        self.test_mode = False  # a test game: /quit goes back to the scenarios
        self._status: StatusLine | None = None
        self._extra = ""
        self._pending: str | None = None
        self._live = ""
        self._server_rows: list[tuple[str, str]] = []
        self._kept = ""  # what was typed when a screen interrupted the line
        self._catalog: CommandCatalog | None = None
        self.completer = SlashCompleter(self._rows, lambda: self._catalog)
        self.panel = TabPanel()
        self.on_fetch: Callable[[str, str], None] | None = None  # (tab, member): fetch it
        self._session = _Session(
            message=self._message,
            bottom_toolbar=self._toolbar,
            completer=self.completer,
            complete_while_typing=True,
            key_bindings=self._keys(),
            input=io.input,
            output=io.output,
            erase_when_done=True,  # what was typed returns as the story's own blocks
            style=Style.from_dict({"bottom-toolbar": "noreverse"}),
        )
        self._session.reserve = lambda: self.budget(self._size().rows, self._typed())[2]
        # Esc acts at once, and keys typed right after it stay keys: Alt+1…8 arrive as
        # Esc and the digit together, well within this.
        self._session.app.ttimeoutlen = ESCAPE_SECONDS
        self._session.app.timeoutlen = ESCAPE_SECONDS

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

    def set_catalog(self, catalog: CommandCatalog) -> None:
        """The server's catalogue: its commands replace /help's rows for suggestions."""
        self._catalog = catalog

    def invalidate(self) -> None:
        app = self._session.app
        if app.is_running:
            app.invalidate()

    async def ask(self) -> str | None:
        """One line; None on Ctrl+D (Ctrl+C clears the line and asks again)."""
        while True:
            kept, self._kept = self._kept, ""
            try:
                return await self._session.prompt_async(default=kept)
            except KeyboardInterrupt:
                continue
            except EOFError:
                return None
            finally:
                self.panel.open = False  # sending a line closes the panel

    def interrupt(self) -> None:
        """A screen needs the terminal: end the waiting ask() with INTERRUPTED, keeping what
        was typed for the next one."""
        app = self._session.app
        if app.is_running and not app.is_done:
            self._kept = self._session.default_buffer.text
            app.exit(result=INTERRUPTED)

    # --- the panel's keys ------------------------------------------------------------------

    def _fetch(self) -> None:
        if self.on_fetch is not None:
            self.on_fetch(self.panel.tab, self.panel.member)

    def _keys(self) -> KeyBindings:
        kb = KeyBindings()
        empty = Condition(lambda: not self._session.default_buffer.text)
        shown = Condition(lambda: self.panel.open)

        @kb.add("tab", filter=empty)
        def _tab(event: KeyPressEvent) -> None:
            if self.panel.open:
                self.panel.step_tab(1)
            else:
                self.panel.select(self.panel.tab)
            self._fetch()

        @kb.add("s-tab", filter=shown)
        def _back_tab(event: KeyPressEvent) -> None:
            self.panel.step_tab(-1)
            self._fetch()

        @kb.add("escape", filter=shown)
        def _close(event: KeyPressEvent) -> None:
            self.panel.open = False

        for n, tab in enumerate(TABS, 1):

            @kb.add("escape", str(n))
            @kb.add(f"f{n}")
            def _open(event: KeyPressEvent, tab: str = tab) -> None:
                self.panel.select(tab)
                self._fetch()

        @kb.add("up", filter=shown & empty)
        def _up(event: KeyPressEvent) -> None:
            self.panel.scroll_by(-1)

        @kb.add("down", filter=shown & empty)
        def _down(event: KeyPressEvent) -> None:
            self.panel.scroll_by(1)

        @kb.add("pageup", filter=shown)
        def _page_up(event: KeyPressEvent) -> None:
            self.panel.scroll_by(-self._page())

        @kb.add("pagedown", filter=shown)
        def _page_down(event: KeyPressEvent) -> None:
            self.panel.scroll_by(self._page())

        @kb.add("left", filter=shown & empty)
        def _left(event: KeyPressEvent) -> None:
            self.panel.step_member(-1)
            self._fetch()

        @kb.add("right", filter=shown & empty)
        def _right(event: KeyPressEvent) -> None:
            self.panel.step_member(1)
            self._fetch()

        return kb

    def _page(self) -> int:
        return max(1, self.budget(self._size().rows, self._typed())[1] - 1)

    # --- drawing -------------------------------------------------------------------------

    def _rows(self) -> list[tuple[str, str]]:
        if self._catalog is not None:
            server = [(self._usage(e), e.help) for e in self._catalog.commands]
            return [*server, *self.local_rows()]
        return [*self._server_rows, *self.local_rows()]

    def local_rows(self) -> list[tuple[str, str]]:
        return local_help(test_mode=self.test_mode)

    @staticmethod
    def _usage(entry: CatalogEntry) -> str:
        """The name to suggest (one per command; an older server's aliases are ignored)."""
        return f"/{entry.name}"

    def erases_when_done(self) -> bool:
        return bool(self._session.app.erase_when_done)

    def _typed(self) -> str:
        return self._session.default_buffer.text

    def budget(self, rows: int, typed: str) -> tuple[int, int, int]:
        """(live area, panel, dropdown) rows, so that with the input and status lines they
        fit the terminal: the dropdown only while a command is typed, the panel when open,
        and the live area what is left, at most a third of the terminal."""
        free = max(0, rows - FIXED_ROWS)
        menu = min(MENU_ROWS, max(0, free - MIN_LIVE)) if typed.startswith("/") else 0
        free -= menu
        wants_live = self._pending is not None or bool(self._live)
        panel = 0
        if self.panel.open:
            keep = min(MIN_LIVE, free) if wants_live else 0
            panel = min(self.panel.height(rows), max(0, free - keep))
        live = min(max(MIN_LIVE, rows // 3), free - panel) if wants_live else 0
        return max(live, 0), panel, menu

    def live_lines(self, rows: int, columns: int, typed: str = "") -> list[str]:
        """The live area: the pending line, then the narration's newest lines, wrapped to
        the width, within the budget."""
        if self._pending is None and not self._live:
            return []
        budget = self.budget(rows, typed)[0]
        lines = [PLAYER + self._pending] if self._pending is not None else []
        narration: list[str] = []
        for paragraph in self._live.split("\n"):
            narration += textwrap.wrap(paragraph, max(columns - 1, 10)) or [""]
        lines = lines[:budget]
        room = budget - len(lines)
        return lines + narration[-room:] if room > 0 else lines

    def _size(self) -> Any:
        return self._session.app.output.get_size()

    def _message(self) -> StyleAndTextTuples:
        size = self._size()
        out: StyleAndTextTuples = []
        live = self.live_lines(size.rows, size.columns, self._typed())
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
        line.append(f"   {HINT_OPEN if self.panel.open else HINT}", style=self._theme.style("dim"))
        if not self.panel.open:
            return fragments(line)
        size = self._size()
        height = self.budget(size.rows, self._typed())[1]
        drawn = self.panel.fragments(size.rows, size.columns, self._theme, height)
        return [*drawn, ("", "\n"), *fragments(line)] if height else fragments(line)
