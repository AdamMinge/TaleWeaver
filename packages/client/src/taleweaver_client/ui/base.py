"""What every screen shares: typed access to the app, errors, and guarded background work."""

from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any, cast

from pydantic import ValidationError
from textual.screen import Screen
from textual.widgets import Static

from ..api import ApiError

if TYPE_CHECKING:
    from .app import TaleWeaverApp

UNAUTHORIZED = 401
INVALID_INPUT = "That's too long or not valid."


class BaseScreen(Screen[None]):
    @property
    def tw(self) -> "TaleWeaverApp":
        from .app import TaleWeaverApp  # noqa: PLC0415 - the app imports the screens

        return cast(TaleWeaverApp, self.app)

    def show_error(self, message: str) -> None:
        self.query_one("#error", Static).update(message)

    async def guarded(self, work: Coroutine[Any, Any, None]) -> None:
        """Run screen work so nothing reaches the player as a traceback: a lost login goes
        to the login screen, other problems become a short message (never input values)."""
        try:
            await work
        except ApiError as e:
            if e.status == UNAUTHORIZED:
                self.tw.logged_out()
            else:
                self.show_error(str(e))
        except ValidationError:  # its text would include what was typed (maybe a password)
            self.show_error(INVALID_INPUT)
        except Exception as e:
            self.show_error(f"Something went wrong ({type(e).__name__}).")

    def start(
        self, work: Coroutine[Any, Any, None], *, group: str = "default", exclusive: bool = True
    ) -> None:
        self.run_worker(self.guarded(work), exclusive=exclusive, group=group)
