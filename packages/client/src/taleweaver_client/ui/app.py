"""The TaleWeaver app: decides where to start, and holds the services every screen uses."""

from typing import ClassVar

from textual.app import App

from ..api import ApiError
from ..config import Credentials
from ..services import Api, ClientServices
from .connect import ConnectScreen
from .games import GamesScreen
from .login import LoginScreen

UNAUTHORIZED = 401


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
        creds = self.credentials()
        if creds is None:
            await self.push_screen(ConnectScreen())
            return
        if creds.token is None:
            await self.push_screen(LoginScreen())
            return
        try:
            await self.api().me()
        except ApiError as e:
            if e.status == UNAUTHORIZED:
                self.services.store.forget_token()
                await self.push_screen(LoginScreen(notice="Please log in again."))
            else:
                await self.push_screen(ConnectScreen(error=str(e)))
            return
        await self.push_screen(GamesScreen())
