"""First run (or an unreachable server): which TaleWeaver server to use."""

import asyncio

from textual.app import ComposeResult
from textual.widgets import Button, Input, Static

from ..config import Credentials
from ..server_check import normalize_server_url
from .base import BaseScreen


class ConnectScreen(BaseScreen):
    def __init__(self, error: str = "") -> None:
        super().__init__()
        self._error = error

    def compose(self) -> ComposeResult:
        yield Static("TaleWeaver", classes="title")
        yield Static("Server address", classes="label")
        yield Input(placeholder="tw.example.com", id="server")
        yield Button("Connect", id="connect", variant="primary")
        yield Static(self._error, id="error")

    def on_mount(self) -> None:
        creds = self.tw.credentials()
        if creds is not None:
            self.query_one("#server", Input).value = creds.server_url
        self.query_one("#server", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "connect":
            self.start(self._connect())

    def on_input_submitted(self, _: Input.Submitted) -> None:
        self.start(self._connect())

    async def _connect(self) -> None:
        from .login import LoginScreen  # noqa: PLC0415 - screens refer to each other

        url = normalize_server_url(self.query_one("#server", Input).value)
        result = await asyncio.to_thread(self.tw.services.check_server, url)
        if not result.ok:
            self.show_error(result.message)
            return
        previous = self.tw.credentials()
        if previous is not None and previous.server_url == url and previous.token:
            self.app.call_later(self.tw.resume)  # same server, still logged in: try again
            return
        username = previous.username if previous and previous.server_url == url else None
        self.tw.services.store.save(Credentials(server_url=url, username=username))
        self.app.call_later(self.app.switch_screen, LoginScreen())
