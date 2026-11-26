"""Logging in, or joining with an invite code."""

from textual.app import ComposeResult
from textual.widgets import Button, Input, Static, TabbedContent, TabPane

from ..api import ApiError
from ..config import Credentials
from .base import BaseScreen


class LoginScreen(BaseScreen):
    def __init__(self, notice: str = "") -> None:
        super().__init__()
        self._notice = notice

    def compose(self) -> ComposeResult:
        yield Static("TaleWeaver", classes="title")
        with TabbedContent(id="tabs"):
            with TabPane("Log in", id="login-tab"):
                yield Input(placeholder="username", id="username")
                yield Input(placeholder="password", password=True, id="password")
                yield Button("Log in", id="login", variant="primary")
            with TabPane("I have an invite", id="invite-tab"):
                yield Input(placeholder="invite code", id="code")
                yield Input(placeholder="choose a username", id="new-username")
                yield Input(
                    placeholder="choose a password (10+ characters)",
                    password=True,
                    id="new-password",
                )
                yield Button("Join", id="redeem", variant="primary")
        yield Static(self._notice, id="error")

    def on_mount(self) -> None:
        creds = self.tw.credentials()
        if creds is not None and creds.username:
            self.query_one("#username", Input).value = creds.username
            self.query_one("#password", Input).focus()
        else:
            self.query_one("#username", Input).focus()

    def show_invite_tab(self) -> None:
        self.query_one("#tabs", TabbedContent).active = "invite-tab"
        self.query_one("#code", Input).focus()  # focus left in the other tab would switch back

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        first = "#code" if event.pane.id == "invite-tab" else "#username"
        self.query_one(first, Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id in ("login", "redeem"):
            self.run_worker(self._submit(event.button.id), exclusive=True)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        action = "redeem" if event.input.id in ("code", "new-username", "new-password") else "login"
        self.run_worker(self._submit(action), exclusive=True)

    def _value(self, selector: str) -> str:
        return self.query_one(selector, Input).value

    async def _submit(self, action: str) -> None:
        from .games import GamesScreen  # noqa: PLC0415 - screens refer to each other

        api = self.tw.api()
        try:
            if action == "login":
                result = await api.login(self._value("#username").strip(), self._value("#password"))
            else:
                result = await api.redeem_invite(
                    self._value("#code").strip(),
                    self._value("#new-username").strip(),
                    self._value("#new-password"),
                )
        except ApiError as e:
            self.show_error(str(e))
            return
        creds = self.tw.credentials()
        server = creds.server_url if creds else ""
        self.tw.services.store.save(
            Credentials(server_url=server, username=result.user.username, token=result.token)
        )
        self.app.call_later(self.app.switch_screen, GamesScreen())
