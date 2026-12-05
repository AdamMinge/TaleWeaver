"""Playing one game in the terminal: the connection (with reconnects and resync), what the
server sends, and what the player types."""

import asyncio
import contextlib
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Protocol

from pydantic import ValidationError
from rich.console import RenderableType
from rich.text import Text
from taleweaver_protocol import (
    CLOSE_UNAUTHORIZED,
    Action,
    CampView,
    Command,
    CommandCatalog,
    ErrorMessage,
    FightView,
    GameSummary,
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

from ..backoff import DEFAULT_BACKOFF, schedule
from ..commands import local_help
from ..connection import (
    CloseReason,
    ConnectionLostError,
    OpenRefusedError,
    PlayConnection,
    reason_for,
)
from ..input import RunLocal, Send, parse_input
from ..services import ClientServices
from ..tabs import TABS
from .io import TermIO
from .panel import TabPanel, member_names, tab_command
from .prompt import INTERRUPTED, PlayPrompt, status_text
from .screens import Screens
from .story import StoryPrinter, card, suggestions_line
from .theme import Theme

THINKING = "The game master is thinking…"
TEST_MARK = "TEST"
WAIT = "Wait for the game master to finish."
NOT_CONNECTED = "Not connected — one moment."
PRESS_ENTER = "Press Enter to return to your games."
INVALID_INPUT = "That's too long or not valid."
REST = "We make camp and rest."  # the GM judges whether it's safe
FIGHT_OVER = "The fight is over."
RECONNECTING = "Reconnecting…"
RECENT_TURNS = 3
HELP = "help"
PARTY = "party"


class Prompt(Protocol):
    panel: TabPanel
    on_fetch: Callable[[str, str], None] | None

    async def ask(self) -> str | None: ...
    def set_status(self, status: StatusLine | None, extra: str = "") -> None: ...
    def live_start(self, action: str) -> None: ...
    def live_feed(self, text: str) -> None: ...
    def live_clear(self) -> None: ...
    def set_commands(self, rows: Iterable[tuple[str, str]]) -> None: ...
    def set_catalog(self, catalog: CommandCatalog) -> None: ...
    def invalidate(self) -> None: ...
    def interrupt(self) -> None: ...


class Screen(Protocol):
    kind: str
    status_line: Callable[[], Text] | None

    async def run(self) -> Any: ...
    def close(self, result: Any = None) -> None: ...
    def update_view(self, view: Any) -> None: ...
    def show_error(self, text: str) -> None: ...
    def set_waiting(self, text: str) -> None: ...


class FightLike(Screen, Protocol):
    def end(self, text: str) -> None: ...


class FormLike(Screen, Protocol):
    """A screen that sends requests (shop, gear, level-up)."""

    waiting: bool

    def resync(self) -> None: ...


Intent = ShopIntent | GearIntent | LevelUpIntent
SendIntent = Callable[[Any], Awaitable[None]]


class ScreenMaker(Protocol):
    def camp(self, view: CampView) -> Screen: ...
    def loot(self, view: LootView) -> Screen: ...
    def fight(self, view: FightView, pick: Callable[[int, int], Awaitable[None]]) -> FightLike: ...
    def shop(self, view: ShopView, send: SendIntent) -> FormLike: ...
    def gear(self, view: GearView, send: SendIntent) -> FormLike: ...
    def levelup(self, view: LevelUpView, send: SendIntent) -> FormLike: ...


PromptFactory = Callable[[TermIO, Theme], Prompt]
ScreenFactory = Callable[[TermIO, Theme], ScreenMaker]


def recent(blocks: list[StoryBlock], turns: int = RECENT_TURNS) -> tuple[list[StoryBlock], int]:
    """The blocks of the last `turns` turns, and how many earlier turns were cut (blocks
    from a server that doesn't number turns are all kept)."""
    numbered = sorted({b.turn for b in blocks if b.turn is not None})
    if len(numbered) <= turns:
        return blocks, 0
    keep = set(numbered[-turns:])
    return [b for b in blocks if b.turn is None or b.turn in keep], len(numbered) - turns


class PlaySession:
    def __init__(  # noqa: PLR0913 - the session's collaborators
        self,
        services: ClientServices,
        io: TermIO,
        theme: Theme,
        *,
        prompt_factory: PromptFactory = PlayPrompt,  # type: ignore[assignment]
        screen_factory: ScreenFactory = Screens,  # type: ignore[assignment]
        backoff: Iterable[float] = DEFAULT_BACKOFF,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._services, self._io, self._theme = services, io, theme
        self._prompt_factory, self._screen_factory = prompt_factory, screen_factory
        self._backoff, self._sleep = list(backoff), sleep

    # --- the session -------------------------------------------------------------------

    async def run(self, game: GameSummary, first_command: str = "") -> None:
        """Play `game`; `first_command` (test mode: "/shop haske") is sent once, when the
        first status line says the connection is up — not again after a reconnect."""
        self._game = game
        self._first_command = first_command
        self._prompt = self._prompt_factory(self._io, self._theme)
        self._screens = self._screen_factory(self._io, self._theme)
        self._waiting_screens: deque[Screen] = deque()
        self._current: Screen | None = None
        self._fight: FightLike | None = None  # the open (or queued) fight screen
        self._forms: dict[str, FormLike] = {}  # kind -> the open shop, gear or level-up
        self._dropping: set[str] = set()  # kinds closed while a request was out
        self._loot_waiting: LootView | None = None  # shown once the fight screen closes
        self._rejoined = False  # a reconnect whose first status line hasn't come yet
        self._fight_resent = False  # this connection sent the fight's screen
        self._printer = StoryPrinter(self._theme, self._io.out.width)
        self._conn: PlayConnection | None = None
        self._last_seq = 0
        self._backlog: dict[int, StoryBlock] | None = None  # seq -> block, while opening
        self._busy = self._ended = False
        self._status: StatusLine | None = None
        self._suggestions: list[str] = []
        self._quiet: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._prompt.on_fetch = self._fetch_tab
        self._say(Text(f"── {game.title} ──", style=self._theme.style("title")))
        self._set_status(None, "Connecting…")
        connection = asyncio.create_task(self._connection_loop())
        try:
            while True:
                if self._waiting_screens:
                    await self._run_screen(self._waiting_screens.popleft())
                    continue
                line = await self._prompt.ask()
                if line is INTERRUPTED:
                    continue
                if line is None or self._ended:
                    return
                if not await self._handle(line):
                    return
        finally:
            connection.cancel()  # its connection closes as it goes
            with contextlib.suppress(asyncio.CancelledError):
                await connection

    def _set_status(self, status: StatusLine | None, extra: str) -> None:
        """The status line; a test game always says so."""
        marks = [TEST_MARK] if self._game.sandbox else []
        self._prompt.set_status(status, " · ".join([*marks, extra] if extra else marks))

    async def _send_first(self, line: str) -> None:
        parsed = parse_input(line, [])
        if isinstance(parsed, Send):
            await self._send(parsed.message)

    def _say(self, renderable: RenderableType) -> None:
        self._io.out.print(renderable)

    def _line(self, text: str, style: str) -> None:
        self._say(Text(text, style=self._theme.style(style)))

    # --- the connection ----------------------------------------------------------------

    async def _connection_loop(self) -> None:
        delays = schedule(self._backoff)
        reconnecting = False
        while True:
            reason, opened = await self._session(reconnecting)
            if not reason.retry:
                self._end(reason)
                return
            if opened:
                delays = schedule(self._backoff)
            reconnecting = True
            for screen in self._open_screens():
                if screen is self._fight or screen in self._forms.values():
                    screen.set_waiting(RECONNECTING)  # the resent state or a resync frees it
            self._line(reason.message, "warning")
            self._set_status(self._status, RECONNECTING)
            await self._sleep(next(delays))

    async def _session(self, reconnecting: bool) -> tuple[CloseReason, bool]:
        creds = self._services.store.load()
        if creds is None or creds.token is None:
            return reason_for(CLOSE_UNAUTHORIZED), False
        try:
            conn, _ = await self._services.connection_factory(
                creds.server_url, creds.token, self._game.id, after_seq=self._last_seq
            )
        except OpenRefusedError as e:
            return e.reason, False
        self._conn = conn
        self._backlog = {} if self._last_seq == 0 else None
        self._turn_over()
        self._rejoined, self._fight_resent = reconnecting, False
        if reconnecting:
            self._line("Reconnected.", "good")
            self._quiet.clear()
            for form in list(self._forms.values()):  # answers lost with the old connection
                form.resync()
        await self._quietly(HELP)
        try:
            async for message in conn.messages():
                self._show(message)
        except ConnectionLostError as e:
            return e.reason, True
        finally:
            self._flush_backlog()
            self._conn = None
            with contextlib.suppress(Exception):  # gone already, or the player left
                await conn.close()
        return reason_for(None), True

    def _end(self, reason: CloseReason) -> None:
        self._ended = True
        self._loot_waiting = None
        if self._fight is not None:  # its Enter closes it; then Enter leaves, as below
            self._fight.end(reason.message)
        if reason.code == CLOSE_UNAUTHORIZED:
            self._services.store.forget_token()
        self._turn_over()
        self._line(reason.message, "hp_bad")
        self._line(PRESS_ENTER, "dim")
        self._set_status(self._status, reason.message)

    async def _send(self, message: Action | Command) -> bool:
        if isinstance(message, Command):
            self._dropping.discard(message.name)  # asked again: its answer is wanted
        if self._conn is None:
            self._line(NOT_CONNECTED, "warning")
            return False
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(message)
        return True

    async def _quietly(self, command: str) -> None:
        self._quiet.add(command)
        if not await self._send(Command(name=command)):
            self._quiet.discard(command)

    # --- what the server sends ------------------------------------------------------------

    def _show(self, message: ServerMessage) -> None:
        if isinstance(message, StoryBlock) and message.seq is not None:
            self._show_stored(message)
            return
        if isinstance(message, NarrationChunk):  # a running turn may stream mid-backlog
            self._prompt.live_feed(message.text)
            return
        self._flush_backlog()
        if isinstance(message, StoryBlock):
            self._print_block(message)
        elif isinstance(message, StatusLine):
            self._check_fight_still_on()
            self._status = message
            self._set_status(message, THINKING if self._busy else "")
            if self._first_command:
                line, self._first_command = self._first_command, ""
                self._spawn(self._send_first(line))
        elif isinstance(message, TurnDone):
            self._turn_over()
            self._refresh_tab()
            self._suggestions = list(message.suggestions)
            if self._suggestions:
                self._say(suggestions_line(self._suggestions, self._theme))
        elif isinstance(message, Panel):
            self._show_panel(message)
        elif isinstance(message, CommandCatalog):
            self._prompt.set_catalog(message)
            self._prompt.panel.members = list(message.members)
        else:
            self._show_other(message)

    def _show_stored(self, block: StoryBlock) -> None:
        if block.seq is None:
            return
        if self._backlog is not None:  # opening: a running turn's blocks may come first
            self._backlog.setdefault(block.seq, block)
            self._last_seq = max(self._last_seq, block.seq)
            return
        if block.seq <= self._last_seq:
            return  # already shown (the server replays from our last seq)
        self._last_seq = block.seq
        self._print_block(block)

    def _show_other(self, message: ServerMessage) -> None:
        if isinstance(message, Notice):
            self._line(message.text, "notice")
        elif isinstance(message, ErrorMessage):
            self._quiet.clear()
            self._turn_over()
            self._line(message.message, "error")
            for screen in self._open_screens():  # shown there too
                screen.show_error(message.message)
        elif isinstance(message, ScreenState):
            self._show_screen(message)

    def _print_block(self, block: StoryBlock) -> None:
        self._prompt.live_clear()
        for renderable in self._printer.feed(block):
            self._say(renderable)

    def _flush_backlog(self) -> None:
        if self._backlog is None:
            return
        held, self._backlog = self._backlog, None
        shown, cut = recent([held[seq] for seq in sorted(held)])
        if cut:
            plural = "turn" if cut == 1 else "turns"
            self._line(f"… {cut} earlier {plural}", "dim")
        for block in shown:
            self._print_block(block)

    def _turn_over(self) -> None:
        self._busy = False
        self._prompt.live_clear()
        self._set_status(self._status, "")

    # --- the tab panel ----------------------------------------------------------------------

    def _fetch_tab(self, tab: str, member: str) -> None:
        """The prompt asks for a tab: fetch it quietly (and the members, the first time)."""
        self._spawn(self._fetch(tab, member))

    async def _fetch(self, tab: str, member: str) -> None:
        if not self._prompt.panel.members and PARTY not in self._quiet:
            await self._quietly(PARTY)
        command = tab_command(tab, member)
        self._quiet.add(tab)
        if not await self._send(command):
            self._quiet.discard(tab)

    def _spawn(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _refresh_tab(self) -> None:
        """After a turn: refetch the open tab, so it matches the status line."""
        panel = self._prompt.panel
        if panel.open:
            self._fetch_tab(panel.tab, panel.member)

    def _show_panel(self, panel: Panel) -> None:
        if panel.panel == HELP:
            self._prompt.set_commands(panel.rows)
        if panel.panel == PARTY:
            self._prompt.panel.members = member_names(panel)
        if panel.panel in TABS and self._prompt.panel.keep(panel):
            self._prompt.invalidate()
        if panel.panel in self._quiet:
            self._quiet.discard(panel.panel)
            return
        if panel.panel == HELP:  # the server's commands, then the client's own
            panel = panel.model_copy(update={"rows": [*panel.rows, *local_help()]})
        currency = self._status.currency if self._status else ""
        self._say(card(panel, self._theme, self._io.out.width(), currency))

    # --- the mechanic screens (they never open each other: play routes them) -------------------

    def _open_screens(self) -> list[Screen]:
        screens = [self._current] if self._current is not None else []
        return screens + [s for s in self._waiting_screens if s is not self._current]

    def _show_screen(self, state: ScreenState) -> None:
        view = state.view
        if isinstance(view, FightView):
            self._fight_resent = True
            if self._fight is not None:
                self._fight.update_view(view)
            else:
                self._fight = self._screens.fight(view, self._pick)
                self._close_forms()
                self._open(self._fight, first=True)
        elif isinstance(view, LootView):
            if self._fight is not None:  # the loot of the fight on screen: after it
                self._loot_waiting = view
            else:
                self._open(self._screens.loot(view))
        elif self._fight is not None:
            return  # nothing opens over a fight (the server refuses those anyway)
        elif isinstance(view, CampView):
            self._open(self._screens.camp(view))
        else:
            self._show_form(view)

    def _open(self, screen: Screen, *, first: bool = False) -> None:
        """Queue a screen; the prompt gives the terminal up (keeping what was typed)."""
        screen.status_line = self._status_text
        if first:
            self._waiting_screens.appendleft(screen)
        else:
            self._waiting_screens.append(screen)
        if self._current is None:
            self._prompt.interrupt()

    def _status_text(self) -> Text:
        return status_text(self._status, self._theme)

    def _close_forms(self) -> None:
        """A fight began: shops, gear and level-up close (the server refuses them now)."""
        forms, self._forms = list(self._forms.values()), {}
        for form in forms:
            if form in self._waiting_screens:
                self._waiting_screens.remove(form)
            form.close(None)

    async def _run_screen(self, screen: Screen) -> None:
        self._current = screen
        try:
            result = await screen.run()
        finally:
            self._current = None
        await self._closed(screen, result)

    def _show_form(self, view: ShopView | GearView | LevelUpView) -> None:
        """Update the open screen of this kind, or open one; a late answer to a screen the
        player closed while it waited is dropped."""
        kind = view.kind
        if kind in self._dropping and kind not in self._forms:
            self._dropping.discard(kind)
            return
        if kind in self._forms:
            self._forms[kind].update_view(view)
            return
        send = self._intent_sender(kind)
        if isinstance(view, ShopView):
            screen = self._screens.shop(view, send)
        elif isinstance(view, GearView):
            screen = self._screens.gear(view, send)
        else:
            screen = self._screens.levelup(view, send)
        self._forms[kind] = screen
        self._open(screen)

    def _intent_sender(self, kind: str) -> SendIntent:
        async def send(intent: Intent) -> None:
            if self._conn is None:
                screen = self._forms.get(kind)
                if screen is not None:
                    screen.show_error(NOT_CONNECTED)
                return
            with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
                await self._conn.send(intent)

        return send

    def _check_fight_still_on(self) -> None:
        """After a reconnect the server sends a fight's screen before the status line: an
        open fight screen with none before it shows a fight that ended meanwhile."""
        rejoined, self._rejoined = self._rejoined, False
        if rejoined and self._fight is not None and not self._fight_resent:
            self._line(FIGHT_OVER, "warning")
            self._fight.end(FIGHT_OVER)

    async def _pick(self, choice: int, step: int) -> None:
        if self._conn is None:
            if self._fight is not None:
                self._fight.show_error(NOT_CONNECTED)
            return
        with contextlib.suppress(ConnectionLostError):  # the connection loop reconnects
            await self._conn.send(ScreenIntent(screen="fight", choice=choice, step=step))

    async def _closed(self, screen: Screen, result: Any) -> None:
        """A screen's result, acted on here: screens never open screens."""
        if screen is self._fight:
            self._fight = None
            if self._loot_waiting is not None:
                loot, self._loot_waiting = self._loot_waiting, None
                self._open(self._screens.loot(loot))
        elif self._forms.get(screen.kind) is screen:
            form = self._forms.pop(screen.kind)
            if form.waiting:
                self._dropping.add(screen.kind)
        elif screen.kind == "camp" and result is not None:
            what, member = result
            if what == "rest":
                await self._play(Send(Action(text=REST)))
            else:
                await self._send(Command(name=what, args=[member]))
        elif screen.kind == "loot" and result == "gear":
            await self._send(Command(name="gear"))

    # --- what the player types ---------------------------------------------------------------

    async def _handle(self, line: str) -> bool:
        """False when the player leaves."""
        try:
            parsed = parse_input(line, self._suggestions)
        except ValidationError:  # an action over 2 000 characters, say
            self._line(INVALID_INPUT, "error")
            return True
        if parsed is None:
            return True
        if isinstance(parsed, RunLocal):
            if parsed.command.name == "quit":
                return False
            if parsed.command.name == "clear":
                self._io.out.clear()
            return True
        await self._play(parsed)
        return True

    async def _play(self, parsed: Send) -> None:
        message = parsed.message
        if isinstance(message, Command):
            self._quiet.discard(message.name)  # asked by the player: show the reply
            await self._send(message)
            return
        if self._busy:
            self._line(WAIT, "warning")
            return
        if await self._send(message):
            self._busy = True
            self._suggestions = []  # acted on: a number typed now means just that number
            self._prompt.live_start(message.text)
            self._set_status(self._status, THINKING)
