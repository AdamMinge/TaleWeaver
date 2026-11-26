"""Playing a game (filled in next: story, input, panels, reconnect)."""

from uuid import UUID

from textual.app import ComposeResult
from textual.widgets import Static

from .base import BaseScreen


class PlayScreen(BaseScreen):
    def __init__(self, game_id: UUID, title: str) -> None:
        super().__init__()
        self.game_id = game_id
        self.game_title = title

    def compose(self) -> ComposeResult:
        yield Static(self.game_title, classes="title")
        yield Static("", id="error")
