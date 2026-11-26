"""Playing: the story, one input line, a side panel, a status line, and reconnecting."""

import asyncio
import contextlib
import itertools
from collections.abc import Iterable, Iterator
from typing import Any, ClassVar
from uuid import UUID

from rich.text import Text
from taleweaver_protocol import ErrorMessage, Notice, Panel, ServerMessage, StoryBlock, TurnDone
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.events import Key, Resize
from textual.widgets import Input, RichLog, Static

from ..connection import CloseReason, ConnectionLostError, OpenRefusedError, PlayConnection
from ..input import Local, Send, parse_input
from .base import BaseScreen
from .story import render_block

DEFAULT_BACKOFF = (1.0, 2.0, 5.0, 10.0)  # then every 10 s


def _schedule(backoff: Iterable[float]) -> Iterator[float]:
    steps = list(backoff) or [10.0]
    return itertools.chain(steps, itertools.repeat(steps[-1]))


class StoryLog(RichLog):
    """A RichLog that re-wraps everything when its width changes (RichLog wraps once)."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(wrap=True, markup=False, auto_scroll=True, min_width=20, **kwargs)
        self._kept: list[Text] = []

    def add(self, text: Text) -> None:
        self._kept.append(text)
        self.write(text)

    def on_resize(self, event: Resize) -> None:
        self.clear()
        for text in self._kept:
            self.write(text)


class PlayScreen(BaseScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("tab", "toggle_panel", "Panel", priority=True),
        Binding("escape", "hide_panel", "Hide panel", show=False),
    ]
    DEFAULT_CSS = """
    PlayScreen { padding: 0 1; }
    #main { height: 1fr; }
    #story { width: 1fr; }
    #panel { width: 40; border-left: solid $accent; padding: 0 1; display: none; }
    #status { color: $text-muted; height: 1; }
    """

    def __init__(
        self, game_id: UUID, title: str, *, backoff: Iterable[float] = DEFAULT_BACKOFF
    ) -> None:
        super().__init__()
        self.game_id = game_id
        self.game_title = title
        self._backoff = list(backoff)
        self._conn: PlayConnection | None = None
        self._suggestions: list[str] = []
        self._hero = ""
        self._ended = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="main"):
            yield StoryLog(id="story")
            yield Static("", id="panel")
        yield Input(placeholder="What do you do?", id="input")
        yield Static("", id="status")

    def on_mount(self) -> None:
        self._set_status("Connecting…")
        self.query_one("#input", Input).focus()
        self.run_worker(self._play(), exclusive=True, group="play")

    # --- the connection loop --------------------------------------------------------

    async def _play(self) -> None:
        delays = _schedule(self._backoff)
        reconnecting = False
        while True:
            reason = await self._session(reconnecting)
            if not reason.retry:
                self._end(reason)
                return
            reconnecting = True
            self._write(Text(reason.message, style="yellow"))
            self._set_status("Reconnecting…")
            await asyncio.sleep(next(delays))

    async def _session(self, reconnecting: bool) -> CloseReason:
        creds = self.tw.credentials()
        if creds is None or creds.token is None:
            return CloseReason(4003, "You were logged out. Please log in again.", retry=False)
        try:
            conn, welcome = await self.tw.services.connection_factory(
                creds.server_url, creds.token, self.game_id
            )
        except OpenRefusedError as e:
            return e.reason
        self._conn = conn
        self._hero = welcome.game.hero_name
        self._set_status()
        if reconnecting:
            self._write(Text("Reconnected.", style="green"))
        try:
            async for message in conn.messages():
                self._show(message)
        except ConnectionLostError as e:
            return e.reason
        finally:
            self._conn = None
        return CloseReason(None, "Connection lost.", retry=True)

    def _end(self, reason: CloseReason) -> None:
        self._ended = True
        self.query_one("#input", Input).disabled = True  # keys now reach the screen
        self._write(Text(reason.message, style="bold red"))
        self._write(Text("Press any key to return to your games.", style="dim"))
        self._set_status(reason.message)

    # --- what the server sends ------------------------------------------------------

    def _show(self, message: ServerMessage) -> None:
        if isinstance(message, StoryBlock):
            self._write(render_block(message))
        elif isinstance(message, TurnDone):
            self._suggestions = list(message.suggestions)
            if self._suggestions:
                listed = "  ".join(f"{i}) {s}" for i, s in enumerate(self._suggestions, 1))
                self._write(Text(f"  {listed}", style="cyan"))
        elif isinstance(message, Panel):
            self._show_panel(message)
        elif isinstance(message, Notice):
            self._write(Text(message.text, style="dim italic"))
        elif isinstance(message, ErrorMessage):
            self._write(Text(message.message, style="red"))

    def _show_panel(self, panel: Panel) -> None:
        body = Text(panel.title + "\n", style="bold")
        width = max((len(label) for label, _ in panel.rows), default=0)
        for label, value in panel.rows:
            body.append(f"{label.ljust(width)}  {value}\n")
        widget = self.query_one("#panel", Static)
        widget.update(body)
        self._set_panel(True)

    def _write(self, text: Text) -> None:
        self.query_one("#story", StoryLog).add(text)

    def _set_panel(self, shown: bool) -> None:
        self.query_one("#panel", Static).display = shown

    def _set_status(self, extra: str = "") -> None:
        parts = [p for p in (self._hero, self.game_title, extra) if p]
        self.query_one("#status", Static).update(" · ".join(parts))

    # --- what the player does -------------------------------------------------------

    def on_input_submitted(self, event: Input.Submitted) -> None:
        parsed = parse_input(event.value, self._suggestions)
        event.input.value = ""
        if parsed is None:
            return
        if isinstance(parsed, Local):
            self.run_worker(self._leave(), group="leave")
            return
        self.run_worker(self._send(parsed), group="send")

    async def _send(self, parsed: Send) -> None:
        if self._conn is None:
            self._write(Text("Not connected — one moment.", style="yellow"))
            return
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(parsed.message)

    async def _leave(self) -> None:
        if self._conn is not None:
            await self._conn.close()
        self.app.call_later(self.app.pop_screen)

    def on_key(self, event: Key) -> None:
        if self._ended:
            event.stop()
            self.app.call_later(self.app.pop_screen)

    def action_toggle_panel(self) -> None:
        self._set_panel(not self.query_one("#panel", Static).display)

    def action_hide_panel(self) -> None:
        if not self.query_one("#input", Input).value:
            self._set_panel(False)
