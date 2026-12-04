"""The way in: the server, a login or an invite, your games, a new game, then play.

Plain `taleweaver --inline` walks through it inline; `/quit` in play comes back to the
games list, and Esc or q on the list leaves.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Mapping, Sequence
from typing import Protocol

from rich.text import Text
from taleweaver_protocol import (
    ArchetypeInfo,
    GameOptionsInfo,
    GameSummary,
    NewGameRequest,
    PackInfo,
)

from taleweaver_client import __version__

from ..api import ApiError
from ..config import ClientSettings, Credentials, SettingsStore
from ..server_check import normalize_server_url
from ..services import Api, ClientServices
from .io import Out, TermIO
from .theme import DARK, LIGHT, Theme
from .widgets import Option, ask_line, choose, confirm, game_options

UNAUTHORIZED = 401
LOG_IN_AGAIN = "Please log in again."
NEW_GAME = "+ New game"
NEEDS_A_NAME = "Your hero needs a name."
GAME_KEYS = {"a": "archive", "l": "log out", "t": "theme"}

FORBIDDEN, NOT_FOUND = 403, 404
ADMINS_ONLY = "Test mode is for admins."
NO_TEST_MODE = "This server has no test mode; update it."
SCENARIOS = "Test scenarios"


class PlayRunner(Protocol):
    """Plays a game; `command` (test mode) is sent once, when connected."""

    def __call__(self, game: GameSummary, command: str = "") -> Awaitable[None]: ...


class Ui(Protocol):
    async def choose(
        self,
        title: str,
        options: Sequence[Option],
        *,
        keys: Mapping[str, str] | None = None,
        start: int = 0,
        hint: str = "",
    ) -> tuple[str, int] | None: ...
    async def ask_line(
        self, label: str, *, secret: bool = False, default: str = ""
    ) -> str | None: ...
    async def confirm(self, question: str) -> bool: ...
    async def options(self, defaults: GameOptionsInfo) -> GameOptionsInfo | None: ...


class PromptUi:
    """The real questions, asked in the terminal."""

    def __init__(self, io: TermIO) -> None:
        self._io = io

    async def choose(
        self,
        title: str,
        options: Sequence[Option],
        *,
        keys: Mapping[str, str] | None = None,
        start: int = 0,
        hint: str = "",
    ) -> tuple[str, int] | None:
        return await choose(self._io, title, options, keys=keys, start=start, hint=hint)

    async def ask_line(self, label: str, *, secret: bool = False, default: str = "") -> str | None:
        return await ask_line(self._io, label, secret=secret, default=default)

    async def confirm(self, question: str) -> bool:
        return await confirm(self._io, question)

    async def options(self, defaults: GameOptionsInfo) -> GameOptionsInfo | None:
        return await game_options(self._io, defaults)


def describe(game: GameSummary) -> str:
    when = game.last_played_at.astimezone().strftime("%d %b %Y")
    return f"{game.title} — {game.hero_name} L{game.hero_level} · {game.pack_id} · {when}"


def pack_option(pack: PackInfo, theme: Theme) -> Option:
    label = Text(pack.name)
    if pack.default:
        label.append("  (default)", style=theme.style("good"))
    return Option(label, pack.description)


def class_option(archetype: ArchetypeInfo) -> Option:
    attributes = ", ".join(f"{k} {v}" for k, v in archetype.attributes.items())
    skills = ", ".join(f"{k} {v}" for k, v in archetype.skills.items())
    return Option(archetype.name, " · ".join(p for p in (attributes, skills) if p))


class Launcher:
    def __init__(  # noqa: PLR0913 - the launcher's collaborators
        self,
        services: ClientServices,
        ui: Ui,
        out: Out,
        theme: Theme,
        play: PlayRunner,
        *,
        settings: SettingsStore | None = None,
        sandbox: bool = False,
    ) -> None:
        self._services, self._ui, self._out, self.theme = services, ui, out, theme
        self._play, self._settings = play, settings
        self._username = ""
        self._sandbox = sandbox  # test mode: prepared scenarios instead of your games
        self.failed = False  # test mode refused (not an admin, or an older server)

    @property
    def _theme(self) -> Theme:
        return self.theme

    # --- small helpers ------------------------------------------------------------------

    def _say(self, text: str, style: str = "") -> None:
        self._out.print(Text(text, style=self._theme.style(style)))

    def _creds(self) -> Credentials | None:
        return self._services.store.load()

    def _api(self) -> Api:
        creds = self._creds()
        if creds is None:
            raise RuntimeError("no server chosen yet")
        return self._services.api_factory(creds.server_url, creds.token)

    # --- the way in ---------------------------------------------------------------------

    async def run(self) -> None:
        banner = Text("TaleWeaver", style=self._theme.style("title"))
        banner.append(f"  {__version__}", style=self._theme.style("dim"))
        self._out.print(banner)
        while True:
            creds = self._creds()
            if creds is None:
                step = await self._connect()
            elif creds.token is None:
                step = await self._login()
            else:
                step = await self._signed_in()
            if not step:
                return

    async def login(self, server: str | None) -> bool:
        """`taleweaver login [server]`: the server (when given) and the login, nothing more;
        True when logged in."""
        if server is not None and not await self._use_server(server):
            return False
        await self._revoke_saved()  # a fresh login was asked for
        while True:
            creds = self._creds()
            if creds is not None and creds.token:
                return True
            step = await self._connect() if creds is None else await self._login()
            if not step:
                return False

    async def _use_server(self, raw: str) -> bool:
        url = normalize_server_url(raw)
        result = await asyncio.to_thread(self._services.check_server, url)
        if not result.ok:
            self._say(result.message, "error")
            return False
        self._say(result.message, "good")
        url = result.url or url
        previous = self._creds()
        if previous is None or previous.server_url != url:
            await self._revoke_saved()  # the old server's token is done with
            self._services.store.save(Credentials(server_url=url))
        return True

    async def _revoke_saved(self) -> None:
        """Forget the saved token, telling its server first (best effort)."""
        creds = self._creds()
        if creds is None or not creds.token:
            return
        with contextlib.suppress(ApiError):
            await self._api().logout()
        self._services.store.forget_token()

    def _toggle_theme(self) -> None:
        light = self.theme.palette is not LIGHT
        self.theme = Theme(LIGHT if light else DARK, color=self.theme.color)
        if self._settings is not None:
            self._settings.save(ClientSettings(theme="light" if light else "dark"))
        self._say("Light colours." if light else "Dark colours.", "dim")

    async def _connect(self) -> bool:
        previous = self._creds()
        raw = await self._ui.ask_line(
            "Server address", default=previous.server_url if previous else ""
        )
        if raw is None or not raw.strip():
            return False
        url = normalize_server_url(raw)
        result = await asyncio.to_thread(self._services.check_server, url)
        if not result.ok:
            self._say(result.message, "error")
            return True
        self._say(result.message, "good")
        url = result.url or url  # an http:// address that moved to https:// is saved as https
        same = previous is not None and previous.server_url == url
        if same and previous is not None and previous.token:
            return True  # still logged in there
        username = previous.username if same and previous is not None else None
        self._services.store.save(Credentials(server_url=url, username=username))
        return True

    async def _login(self) -> bool:
        options = [Option("Log in"), Option("Redeem an invite"), Option("Use another server")]
        picked = await self._ui.choose("Log in", options)
        if picked is None:
            return False
        if picked[1] == 2:  # noqa: PLR2004 - the third option
            return await self._connect()
        creds = self._creds()
        default = self._username or (creds.username if creds and creds.username else "")
        try:
            if picked[1] == 0:
                username = await self._ui.ask_line("Username", default=default)
                password = await self._ui.ask_line("Password", secret=True) if username else None
                if not username or password is None:
                    return True
                self._username = username.strip()
                result = await self._api().login(self._username, password)
            else:
                code = await self._ui.ask_line("Invite code")
                username = await self._ui.ask_line("Choose a username") if code else None
                password = (
                    await self._ui.ask_line("Choose a password (10+ characters)", secret=True)
                    if username
                    else None
                )
                if not code or not username or password is None:
                    return True
                self._username = username.strip()
                result = await self._api().redeem_invite(code.strip(), self._username, password)
        except ApiError as e:
            self._say(str(e), "error")
            return True
        server = creds.server_url if creds else ""
        self._services.store.save(
            Credentials(server_url=server, username=result.user.username, token=result.token)
        )
        self._say(f"Welcome, {result.user.username}.", "good")
        return True

    async def _signed_in(self) -> bool:
        try:
            await self._api().me()
        except ApiError as e:
            if e.status == UNAUTHORIZED:
                self._services.store.forget_token()
                self._say(LOG_IN_AGAIN, "warning")
                return True
            return await self._unreachable(e)
        return await (self._scenarios() if self._sandbox else self._games())

    async def _unreachable(self, error: ApiError) -> bool:
        """The server didn't answer: try again, pick another, or (Esc) leave."""
        self._say(str(error), "error")
        options = [Option("Try again"), Option("Use another server")]
        picked = await self._ui.choose("Can't reach the server", options)
        if picked is None:
            return False
        return True if picked[1] == 0 else await self._connect()

    # --- test mode ------------------------------------------------------------------------

    async def _scenarios(self) -> bool:
        """Pick a scenario, play its fresh test game, back to the list; Esc leaves."""
        while True:
            try:
                scenarios = await self._api().scenarios()
            except ApiError as e:
                return self._refused(e)
            options = [Option(s.title, s.summary) for s in scenarios]
            picked = await self._ui.choose(SCENARIOS, options)
            if picked is None:
                return False
            try:
                started = await self._api().start_scenario(scenarios[picked[1]].id)
            except ApiError as e:
                self._say(str(e), "error")
                continue
            await self._play(started.game, started.command)

    def _refused(self, error: ApiError) -> bool:
        if error.status == UNAUTHORIZED:
            return self._forget()
        message = {FORBIDDEN: ADMINS_ONLY, NOT_FOUND: NO_TEST_MODE}.get(error.status or 0)
        self._say(message or str(error), "error")
        self.failed = True
        return False

    # --- your games -----------------------------------------------------------------------

    async def _games(self) -> bool:
        while True:
            try:
                games = [g for g in await self._api().games() if g.status != "archived"]
            except ApiError as e:
                if e.status == UNAUTHORIZED:
                    return self._forget()
                return await self._unreachable(e)
            options = [Option(describe(g)) for g in games] + [Option(NEW_GAME)]
            picked = await self._ui.choose("Your games", options, keys=GAME_KEYS)
            if picked is None:
                return False
            key, index = picked
            game = games[index] if index < len(games) else None
            if key == "l":
                await self._logout()
                return True
            if key == "t":
                self._toggle_theme()
                continue
            if key == "a" and game is not None:
                if await self._ui.confirm(f"Archive “{game.title}”?"):
                    try:
                        await self._api().archive_game(game.id)
                    except ApiError as e:
                        self._say(str(e), "error")
                    else:
                        self._say(f"Archived “{game.title}”.", "dim")
            elif key == "enter":
                chosen = game if game is not None else await self._new_game()
                if chosen is not None:
                    await self._play(chosen)

    def _forget(self) -> bool:
        self._services.store.forget_token()
        self._say(LOG_IN_AGAIN, "warning")
        return True

    async def _logout(self) -> None:
        with contextlib.suppress(ApiError):  # the token is forgotten here either way
            await self._api().logout()
        self._services.store.forget_token()
        self._say("Logged out.", "dim")

    # --- a new game -------------------------------------------------------------------------

    async def _new_game(self) -> GameSummary | None:
        api = self._api()
        try:
            listed = await api.packs()
        except ApiError as e:
            self._say(str(e), "error")
            return None
        packs = sorted(listed, key=lambda p: not p.default)  # stable: the default first
        while True:
            picked = await self._ui.choose("Pack", [pack_option(p, self._theme) for p in packs])
            if picked is None:
                return None
            pack = packs[picked[1]]
            try:
                archetypes = await api.archetypes(pack.pack_id)
            except ApiError as e:
                self._say(str(e), "error")
                continue  # back to the pack
            klass = await self._ui.choose("Class", [class_option(a) for a in archetypes])
            if klass is None:
                continue  # back to the pack
            created = await self._details(api, pack, archetypes[klass[1]])
            if created is not None:
                return created

    async def _details(
        self, api: Api, pack: PackInfo, archetype: ArchetypeInfo
    ) -> GameSummary | None:
        while True:
            hero = await self._ui.ask_line("Hero's name")
            if hero is None:
                return None
            if hero.strip():
                break
            self._say(NEEDS_A_NAME, "error")
        title = await self._ui.ask_line("Title (optional)")
        premise = await self._ui.ask_line("Premise (optional)") if title is not None else None
        if title is None or premise is None:
            return None
        options = await self._ui.options(GameOptionsInfo())
        if options is None:
            return None
        request = NewGameRequest(
            pack_id=pack.pack_id,
            archetype_id=archetype.id,
            hero_name=hero.strip(),
            title=title.strip(),
            premise=premise.strip(),
            options=options,
        )
        try:
            game_id = await api.create_game(request)
            return next(g for g in await api.games() if g.id == game_id)
        except (ApiError, StopIteration) as e:
            self._say(str(e) or "The game couldn't be created.", "error")
            return None
