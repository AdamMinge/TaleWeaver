"""What every screen shares: typed access to the app, and showing an error."""

from typing import TYPE_CHECKING, cast

from textual.screen import Screen
from textual.widgets import Static

if TYPE_CHECKING:
    from .app import TaleWeaverApp


class BaseScreen(Screen[None]):
    @property
    def tw(self) -> "TaleWeaverApp":
        from .app import TaleWeaverApp  # noqa: PLC0415 - the app imports the screens

        return cast(TaleWeaverApp, self.app)

    def show_error(self, message: str) -> None:
        self.query_one("#error", Static).update(message)
