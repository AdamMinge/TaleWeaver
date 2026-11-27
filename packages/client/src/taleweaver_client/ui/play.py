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
    CampView,
    Command,
    ErrorMessage,
    FightView,
    GearIntent,
    GearView,
    LevelUpIntent,
    LevelUpView,
    LootView,
    NarrationChunk,
    Notice,
    Panel,
    ScreenIntent,
    ScreenState,
    ServerMessage,
    ShopIntent,
    ShopView,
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
from .camp import CampScreen, Choice
from .fight import FightScreen
from .gear import GearScreen
from .levelup import LevelUpScreen
from .loot import LootScreen
from .shop import ShopScreen
from .side_panel import LABELS, LEGACY_ALT_DIGITS, TABS, SidePanel
from .status import render_status
from .story import render_block

DEFAULT_BACKOFF = (1.0, 2.0, 5.0, 10.0)  # then every 10 s
THINKING = "The game master is thinking…"
WAIT = "Wait for the game master to finish."
FIGHT_OVER = "The fight is over."
REST = "We make camp and rest."  # the GM judges whether it's safe
TAB_COMMANDS = {"gear": "worn"}  # /gear opens the gear screen; the tab's panel is /worn
NOT_CONNECTED = "Not connected — one moment."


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


class PlayInput(Input):
    """The play line. Terminals without the kitty keyboard protocol send Alt+1…8 as
    ESC 1…8, which Textual reads as printable characters (¡ ™ £ …) that an Input would
    type before any binding sees them: here they open the side panel's tabs instead."""

    async def _on_key(self, event: Key) -> None:
        if event.key in LEGACY_ALT_DIGITS:
            event.stop()
            event.prevent_default()
            await self.screen.run_action(f"open_tab({LEGACY_ALT_DIGITS.index(event.key) + 1})")
            return
        await super()._on_key(event)


class PlayScreen(BaseScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("tab", "toggle_panel", "Panel", priority=True),
        Binding("escape", "hide_panel", "Hide panel", show=False),
        Binding("left", "step_tab(-1)", "Previous tab", show=False, priority=True),
        Binding("right", "step_tab(1)", "Next tab", show=False, priority=True),
        *(
            Binding(f"alt+{n}", f"open_tab({n})", LABELS[tab], show=False, priority=True)
            for n, tab in enumerate(TABS, 1)
        ),
    ]
    DEFAULT_CSS = """
    PlayScreen { padding: 0 1; }
    #main { height: 1fr; }
    #story { width: 1fr; }
    #panel {
        width: 40; max-width: 50%; border-left: solid $accent; padding: 0 1; display: none;
    }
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
        self._quiet: set[str] = set()  # tabs refreshed by the client: their replies don't pop up
        self._fight: FightScreen | None = None  # the open fight screen
        self._shop: ShopScreen | None = None  # the open shop screen
        self._gear: GearScreen | None = None  # the open gear screen
        self._levelup: LevelUpScreen | None = None  # the open level-up screen
        # Screens closed while a request was out: their late answer must not reopen them.
        self._dropping: set[str] = set()
        self._loot_waiting: LootView | None = None  # shown once the fight screen closes
        self._rejoined = False  # a reconnect whose first status line hasn't come yet
        self._fight_resent = False  # this connection sent the fight's screen

    def compose(self) -> ComposeResult:
        with Horizontal(id="main"):
            yield StoryLog(id="story")
            yield SidePanel(id="panel")
        yield Static("", id="live")
        yield PlayInput(placeholder="What do you do?", id="input")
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
            for screen in (self._fight, self._shop, self._gear, self._levelup):
                if screen is not None:
                    screen.set_waiting("Reconnecting…")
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
        self._rejoined, self._fight_resent = reconnecting, False
        self._hero = welcome.game.hero_name
        self._turn_over()  # whatever was streaming comes back as stored blocks, if it committed
        if reconnecting:
            self._write(Text("Reconnected.", style="green"))
            self._quiet.clear()  # replies to the old connection's requests won't come
            self._refresh_tab()
            for open_screen in (self._shop, self._gear, self._levelup):  # answers lost with them
                if open_screen is not None:
                    open_screen.resync()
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
        self._loot_waiting = None
        if self._fight is not None:  # its Enter closes it; then any key leaves, as below
            self._fight.end(reason.message)
        self._end_reason = reason
        self.query_one("#input", Input).disabled = True  # keys now reach the screen
        self._write(Text(reason.message, style="bold red"))
        self._write(Text("Press any key to return to your games.", style="dim"))
        self._set_status(reason.message)

    # --- what the server sends ------------------------------------------------------

    def _show(self, message: ServerMessage) -> None:
        if isinstance(message, StatusLine):
            self._check_fight_still_on()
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
            self._refresh_tab()
            self._suggestions = list(message.suggestions)
            if self._suggestions:
                listed = "  ".join(f"{i}) {s}" for i, s in enumerate(self._suggestions, 1))
                self._write(Text(f"  {listed}", style="cyan"))
        elif isinstance(message, Panel):
            self._show_panel(message)
        elif isinstance(message, Notice):
            self._write(Text(message.text, style="dim italic"))
        elif isinstance(message, ErrorMessage):
            self._show_error(message)
        elif isinstance(message, ScreenState):
            self._show_screen(message)

    def _show_error(self, message: ErrorMessage) -> None:
        self._quiet.clear()  # it may answer a refresh: don't let that tag linger
        self._turn_over()
        self._write(Text(message.message, style="red"))
        for screen in (self._fight, self._shop, self._gear, self._levelup):  # shown there too
            if screen is not None:
                screen.show_error(message.message)

    # --- mechanic screens ---------------------------------------------------------------

    def _show_screen(self, state: ScreenState) -> None:
        """Open, update or queue a screen: they never open each other (spec §12)."""
        view = state.view
        if isinstance(view, FightView | LootView):
            self._show_fight(view)
        elif isinstance(view, CampView):
            if self._fight is None:
                self.app.push_screen(CampScreen(view), self._camp_closed)
        else:
            self._show_form(view)

    def _show_fight(self, view: FightView | LootView) -> None:
        if isinstance(view, LootView):
            if self._fight is not None:  # the loot of the fight on screen: after it
                self._loot_waiting = view
            else:
                self.app.push_screen(LootScreen(view), self._loot_closed)
            return
        self._fight_resent = True
        if self._fight is not None:
            self._fight.update_view(view)
        else:
            self._fight = FightScreen(view, self._pick)
            self.app.push_screen(self._fight, self._fight_closed)

    def _show_form(self, view: ShopView | GearView | LevelUpView) -> None:
        """A shop, gear or level-up view: update the open screen, or open one (never over a
        fight; the server refuses those anyway). A late answer to a screen the player closed
        while it waited is dropped."""
        if view.kind in self._dropping and self._form(view.kind) is None:
            self._dropping.discard(view.kind)
            return
        if isinstance(view, ShopView):
            if self._shop is not None:
                self._shop.update_view(view)
            elif self._fight is None:
                self._shop = ShopScreen(view, self._send_shop)
                self.app.push_screen(self._shop, self._shop_closed)
        elif isinstance(view, GearView):
            if self._gear is not None:
                self._gear.update_view(view)
            elif self._fight is None:
                self._gear = GearScreen(view, self._send_gear)
                self.app.push_screen(self._gear, self._gear_closed)
        elif self._levelup is not None:
            self._levelup.update_view(view)
        elif self._fight is None:
            self._levelup = LevelUpScreen(view, self._send_levelup)
            self.app.push_screen(self._levelup, self._levelup_closed)

    def _form(self, kind: str) -> ShopScreen | GearScreen | LevelUpScreen | None:
        return {"shop": self._shop, "gear": self._gear, "levelup": self._levelup}.get(kind)

    def _closed_while_waiting(self, kind: str) -> None:
        screen = self._form(kind)
        if screen is not None and screen.waiting:
            self._dropping.add(kind)

    def _shop_closed(self, _: None = None) -> None:
        self._closed_while_waiting("shop")
        self._shop = None

    def _gear_closed(self, _: None = None) -> None:
        self._closed_while_waiting("gear")
        self._gear = None

    def _levelup_closed(self, _: None = None) -> None:
        self._closed_while_waiting("levelup")
        self._levelup = None

    def _camp_closed(self, choice: Choice = None) -> None:
        """Screens never open screens: the camp's choice comes back here."""
        if choice is None:
            return
        what, member = choice
        message: Action | Command = (
            Action(text=REST) if what == "rest" else Command(name=what, args=[member])
        )
        self.start(self._send(Send(message)), group="send", exclusive=False)

    async def _send_levelup(self, intent: LevelUpIntent) -> None:
        if self._conn is None:
            if self._levelup is not None:
                self._levelup.show_error(NOT_CONNECTED)
            return
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(intent)

    def _loot_closed(self, choice: str | None = None) -> None:
        if choice == "gear":  # screens never open screens: the play screen asks for it
            self.start(self._send(Send(Command(name="gear"))), group="send", exclusive=False)

    async def _send_gear(self, intent: GearIntent) -> None:
        if self._conn is None:
            if self._gear is not None:
                self._gear.show_error(NOT_CONNECTED)
            return
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(intent)

    async def _send_shop(self, intent: ShopIntent) -> None:
        if self._conn is None:
            if self._shop is not None:
                self._shop.show_error(NOT_CONNECTED)
            return
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(intent)

    def _fight_closed(self, _: None = None) -> None:
        self._fight = None
        if self._loot_waiting is not None:
            loot, self._loot_waiting = self._loot_waiting, None
            self.app.push_screen(LootScreen(loot), self._loot_closed)

    def _check_fight_still_on(self) -> None:
        """After a reconnect the server sends a fight's screen before the status line:
        an open fight screen with none before it shows a fight that ended meanwhile."""
        rejoined, self._rejoined = self._rejoined, False
        if rejoined and self._fight is not None and not self._fight_resent:
            self._write(Text(FIGHT_OVER, style="yellow"))
            self._fight.end(FIGHT_OVER)

    async def _pick(self, choice: int, step: int) -> None:
        if self._conn is None:
            if self._fight is not None:
                self._fight.show_error(NOT_CONNECTED)
            return
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(ScreenIntent(screen="fight", choice=choice, step=step))

    def _show_panel(self, panel: Panel) -> None:
        if panel.panel == "help":  # the server's commands, then the client's own
            panel = panel.model_copy(update={"rows": [*panel.rows, *local_help()]})
        quiet = panel.panel in self._quiet
        self._quiet.discard(panel.panel)
        side = self.query_one("#panel", SidePanel)
        if quiet:  # the client's own refresh: keep it, never pop the panel open
            side.show(panel)
            return
        if panel.panel in TABS:
            side.select(panel.panel)
        side.show(panel)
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
        self.query_one("#panel", SidePanel).display = shown

    def _panel_shown(self) -> bool:
        return bool(self.query_one("#panel", SidePanel).display)

    def _fetch(self, tab: str, *, quiet: bool = False) -> None:
        """Ask the server for a tab's panel (quiet: the reply must not pop the panel up)."""
        if quiet:
            self._quiet.add(tab)
        # Its own group, never exclusive: a fetch must never cancel what the player is doing
        # (leaving, sending) nor be cancelled by it.
        command = Command(name=TAB_COMMANDS.get(tab, tab))
        self.start(self._send(Send(command)), group="fetch", exclusive=False)

    def _refresh_tab(self) -> None:
        """After a turn or a reconnect: refetch the open tab, so it matches the status bar."""
        side = self.query_one("#panel", SidePanel)
        if self._panel_shown() and side.current in TABS:
            self._fetch(side.current, quiet=True)

    def _open_tab(self, tab: str) -> None:
        self.query_one("#panel", SidePanel).select(tab)
        self._set_panel(True)
        self._fetch(tab)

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
        if isinstance(parsed.message, Command):  # the player's own ask is never quiet
            self._quiet.discard(parsed.message.name.lstrip("/").lower())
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
        if isinstance(parsed.message, Command):  # asked for again: its screen may open
            self._dropping.discard(parsed.message.name.lstrip("/").lower())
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
        side = self.query_one("#panel", SidePanel)
        if self._panel_shown():
            self._set_panel(False)
            return
        self._set_panel(True)
        if side.current in TABS:  # show what's kept, and fetch it fresh
            self._fetch(side.current, quiet=True)

    _PANEL_ACTIONS = frozenset({"toggle_panel", "hide_panel", "step_tab", "open_tab"})

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Once the game has ended, every key means "back to your games" (see on_key)."""
        return not (self._ended and action in self._PANEL_ACTIONS)

    def action_open_tab(self, n: int) -> None:
        self._open_tab(TABS[n - 1])

    def action_step_tab(self, step: int) -> None:
        field = self.query_one("#input", Input)
        if field.value or not self._panel_shown():  # typing: the arrows move the cursor
            if step < 0:
                field.action_cursor_left()
            else:
                field.action_cursor_right()
            return
        self._open_tab(self.query_one("#panel", SidePanel).next_tab(step))

    def action_hide_panel(self) -> None:
        if not self.query_one("#input", Input).value:
            self._set_panel(False)
