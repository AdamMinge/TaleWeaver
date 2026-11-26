"""The TaleWeaver app: decides where to start, and holds the services every screen uses."""

from typing import ClassVar

from textual.app import App
from textual.screen import Screen

from ..api import ApiError
from ..config import Credentials
from ..services import Api, ClientServices
from .connect import ConnectScreen
from .games import GamesScreen
from .login import LoginScreen

UNAUTHORIZED = 401
LOG_IN_AGAIN = "Please log in again."


class TaleWeaverApp(App[None]):
    TITLE = "TaleWeaver"
    CSS_PATH = "app.tcss"
    ENABLE_COMMAND_PALETTE: ClassVar[bool] = False

    def __init__(self, services: ClientServices) -> None:
        super().__init__()
        self.services = services

    def credentials(self) -> Credentials | None:
        return self.services.store.load()

    def api(self) -> Api:
        """The REST API as the logged-in player (or anonymous before login)."""
        creds = self.credentials()
        if creds is None:
            raise RuntimeError("no server chosen yet")
        return self.services.api_factory(creds.server_url, creds.token)

    def on_mount(self) -> None:
        self.run_worker(self._start(), exclusive=True)

    async def _start(self) -> None:
        await self.push_screen(await self.first_screen())

    async def first_screen(self) -> Screen[None]:
        """Where to begin, from the saved login: connect, log in, or straight to the games."""
        creds = self.credentials()
        if creds is None:
            return ConnectScreen()
        if creds.token is None:
            return LoginScreen()
        try:
            await self.api().me()
        except ApiError as e:
            if e.status == UNAUTHORIZED:
                self.services.store.forget_token()
                return LoginScreen(notice=LOG_IN_AGAIN)
            return ConnectScreen(error=str(e))  # the login is kept for when the server is back
        return GamesScreen()

    async def resume(self) -> None:
        """Start over from the saved login, replacing whatever screens are open."""
        target = await self.first_screen()
        while len(self.screen_stack) > 2:  # noqa: PLR2004 - keep the default screen and the top
            self.pop_screen()
        await self.switch_screen(target)

    def logged_out(self) -> None:
        """The server no longer accepts the token: forget it and ask to log in again."""
        self.services.store.forget_token()

        async def to_login() -> None:
            while len(self.screen_stack) > 2:  # noqa: PLR2004
                self.pop_screen()
            await self.switch_screen(LoginScreen(notice=LOG_IN_AGAIN))

        self.call_later(to_login)
