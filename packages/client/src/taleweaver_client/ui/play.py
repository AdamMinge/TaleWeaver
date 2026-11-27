"""Playing: the story, one input line, a side panel, a status line, and reconnecting."""

import asyncio
import contextlib
import itertools
from collections.abc import Awaitable, Callable, Iterable, Iterator
from typing import Any, ClassVar
from uuid import UUID

from rich.text import Text
from taleweaver_protocol import (
    CLOSE_UNAUTHORIZED,
    Action,
    ErrorMessage,
    NarrationChunk,
    Notice,
    Panel,
    ServerMessage,
    StatusLine,
    StoryBlock,
    TurnDone,
)
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.events import Key, Resize
from textual.widgets import Input, RichLog, Static

from ..commands import local_help
from ..connection import (
    CloseReason,
    ConnectionLostError,
    OpenRefusedError,
    PlayConnection,
    reason_for,
)
from ..input import RunLocal, Send, parse_input
from .base import BaseScreen
from .status import render_status
from .story import render_block

DEFAULT_BACKOFF = (1.0, 2.0, 5.0, 10.0)  # then every 10 s
THINKING = "The game master is thinking…"
WAIT = "Wait for the game master to finish."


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

    def forget(self) -> None:
        """Drop what's shown (a resize no longer brings it back)."""
        self._kept.clear()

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
    #live { height: auto; max-height: 12; padding: 0 1; display: none; }
    #status { color: $text-muted; height: 1; }
    """

    def __init__(
        self,
        game_id: UUID,
        title: str,
        *,
        backoff: Iterable[float] = DEFAULT_BACKOFF,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__()
        self.game_id = game_id
        self.game_title = title
        self._backoff = list(backoff)
        self._sleep = sleep
        self._leaving = False
        self._conn: PlayConnection | None = None
        self._suggestions: list[str] = []
        self._hero = ""
        self._ended = False
        self._end_reason = reason_for(None)
        self._last_seq = 0  # the newest stored story block shown; sent when reconnecting
        self._status: StatusLine | None = None  # the hero at a glance, as last reported
        self._busy = False  # an action is with the game master
        self._pending = ""  # the action being played, shown above its live narration
        self._streamed = ""  # narration so far; the turn's stored blocks replace it

    def compose(self) -> ComposeResult:
        with Horizontal(id="main"):
            yield StoryLog(id="story")
            yield Static("", id="panel")
        yield Static("", id="live")
        yield Input(placeholder="What do you do?", id="input")
        yield Static("", id="status")

    def on_mount(self) -> None:
        self._set_status("Connecting…")
        self.query_one("#input", Input).focus()
        self.start(self._play(), group="play")

    # --- the connection loop --------------------------------------------------------

    async def _play(self) -> None:
        delays = _schedule(self._backoff)
        reconnecting = False
        while True:
            reason, connected = await self._session(reconnecting)
            if self._leaving:
                return
            if not reason.retry:
                self._end(reason)
                return
            if connected:  # a fresh drop: start the backoff from its first step again
                delays = _schedule(self._backoff)
            reconnecting = True
            self._write(Text(reason.message, style="yellow"))
            self._set_status("Reconnecting…")
            await self._sleep(next(delays))

    async def _session(self, reconnecting: bool) -> tuple[CloseReason, bool]:
        """One connection, start to end: its close reason, and whether it ever opened."""
        creds = self.tw.credentials()
        if creds is None or creds.token is None:
            return reason_for(CLOSE_UNAUTHORIZED), False
        try:
            conn, welcome = await self.tw.services.connection_factory(
                creds.server_url, creds.token, self.game_id, after_seq=self._last_seq
            )
        except OpenRefusedError as e:
            return e.reason, False
        self._conn = conn
        self._hero = welcome.game.hero_name
        self._turn_over()  # whatever was streaming comes back as stored blocks, if it committed
        if reconnecting:
            self._write(Text("Reconnected.", style="green"))
        try:
            async for message in conn.messages():
                self._show(message)
        except ConnectionLostError as e:
            return e.reason, True
        finally:
            self._conn = None
        return reason_for(None), True

    def _end(self, reason: CloseReason) -> None:
        self._ended = True
        self._end_reason = reason
        self.query_one("#input", Input).disabled = True  # keys now reach the screen
        self._write(Text(reason.message, style="bold red"))
        self._write(Text("Press any key to return to your games.", style="dim"))
        self._set_status(reason.message)

    # --- what the server sends ------------------------------------------------------

    def _show(self, message: ServerMessage) -> None:
        if isinstance(message, StatusLine):
            self._status = message
            self._set_status(THINKING if self._busy else "")
        elif isinstance(message, NarrationChunk):
            self._streamed += message.text
            self._show_live()
        elif isinstance(message, StoryBlock):
            self._clear_live()
            if message.seq is not None:
                if message.seq <= self._last_seq:
                    return  # already shown (the server replays from our last seq)
                self._last_seq = message.seq
            self._write(render_block(message))
        elif isinstance(message, TurnDone):
            self._turn_over()
            self._suggestions = list(message.suggestions)
            if self._suggestions:
                listed = "  ".join(f"{i}) {s}" for i, s in enumerate(self._suggestions, 1))
                self._write(Text(f"  {listed}", style="cyan"))
        elif isinstance(message, Panel):
            self._show_panel(message)
        elif isinstance(message, Notice):
            self._write(Text(message.text, style="dim italic"))
        elif isinstance(message, ErrorMessage):
            self._turn_over()
            self._write(Text(message.message, style="red"))

    def _show_panel(self, panel: Panel) -> None:
        if panel.panel == "help":  # the server's commands, then the client's own
            panel = panel.model_copy(update={"rows": [*panel.rows, *local_help()]})
        body = Text(panel.title + "\n", style="bold")
        width = max((len(label) for label, _ in panel.rows), default=0)
        for label, value in panel.rows:
            body.append(f"{label.ljust(width)}  {value}\n")
        widget = self.query_one("#panel", Static)
        widget.update(body)
        self._set_panel(True)

    # --- the turn being played ------------------------------------------------------

    def _show_live(self) -> None:
        body = Text()
        if self._pending:
            body.append(f"▸ {self._pending}", style="bold")
            if self._streamed:
                body.append("\n")
        body.append(self._streamed)
        widget = self.query_one("#live", Static)
        widget.update(body)
        widget.display = bool(self._pending or self._streamed)

    def _clear_live(self) -> None:
        self._pending = self._streamed = ""
        self._show_live()

    def _turn_over(self) -> None:
        self._busy = False
        self._clear_live()
        self._set_status()

    def _write(self, text: Text) -> None:
        self.query_one("#story", StoryLog).add(text)

    def _set_panel(self, shown: bool) -> None:
        self.query_one("#panel", Static).display = shown

    def _set_status(self, extra: str = "") -> None:
        title = " · ".join(p for p in (self._hero, self.game_title) if p)
        self.query_one("#status", Static).update(render_status(self._status, title, extra))

    # --- what the player does -------------------------------------------------------

    def show_error(self, message: str) -> None:
        self._write(Text(message, style="red"))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text, event.input.value = event.value, ""
        self.start(self._handle(text), group="send")

    async def _handle(self, text: str) -> None:
        parsed = parse_input(text, self._suggestions)  # ValidationError: too long → a message
        if parsed is None:
            return
        if isinstance(parsed, RunLocal):
            await parsed.command.run(self, parsed.args)
            return
        await self._send(parsed)

    # --- what local commands may ask --------------------------------------------------

    async def leave(self) -> None:
        await self._leave()

    def clear_story(self) -> None:
        log = self.query_one("#story", StoryLog)
        log.clear()
        log.forget()

    async def _send(self, parsed: Send) -> None:
        action = isinstance(parsed.message, Action)
        if action and self._busy:
            self._write(Text(WAIT, style="yellow"))
            return
        if self._conn is None:
            self._write(Text("Not connected — one moment.", style="yellow"))
            return
        if isinstance(parsed.message, Action):
            self._suggestions = []  # acted on: a number typed now means just that number
            self._busy, self._pending, self._streamed = True, parsed.message.text, ""
            self._show_live()
            self._set_status(THINKING)
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(parsed.message)

    async def _leave(self) -> None:
        if self._leaving:
            return
        self._leaving = True  # also stops the connection loop from reconnecting
        if self._conn is not None:
            await self._conn.close()
        self.app.call_later(self.app.pop_screen)

    def on_key(self, event: Key) -> None:
        if not self._ended:
            return
        event.stop()
        if self._leaving:
            return
        self._leaving = True
        if self._end_reason.code == CLOSE_UNAUTHORIZED:
            self.tw.logged_out()
        else:
            self.app.call_later(self.app.pop_screen)

    def action_toggle_panel(self) -> None:
        self._set_panel(not self.query_one("#panel", Static).display)

    def action_hide_panel(self) -> None:
        if not self.query_one("#input", Input).value:
            self._set_panel(False)
