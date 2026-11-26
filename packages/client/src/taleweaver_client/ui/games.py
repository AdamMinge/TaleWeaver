"""Your games: continue one, start a new one, archive, log out."""

import contextlib
from typing import ClassVar

from taleweaver_protocol import GameSummary
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from ..api import ApiError
from .base import BaseScreen

EMPTY = "No games yet — press n to start one."


def describe(game: GameSummary) -> str:
    when = game.last_played_at.astimezone().strftime("%d %b %Y")
    return f"{game.title} — {game.hero_name} L{game.hero_level} · {when}"


class GamesScreen(BaseScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("n", "new", "New game"),
        Binding("a", "archive", "Archive"),
        Binding("l", "logout", "Log out"),
        Binding("q", "quit", "Quit"),
        Binding("y", "confirm", "Yes", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._games: list[GameSummary] = []
        self._pending_archive: GameSummary | None = None

    def compose(self) -> ComposeResult:
        yield Static("Your games", classes="title")
        yield OptionList(id="games")
        yield Static("", id="empty")
        yield Static("", id="confirm")
        yield Static("", id="error")
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._load(), exclusive=True)

    def on_screen_resume(self) -> None:
        self.run_worker(self._load(), exclusive=True)

    async def _load(self) -> None:
        try:
            self._games = await self.tw.api().games()
        except ApiError as e:
            self.show_error(str(e))
            return
        options = self.query_one("#games", OptionList)
        options.clear_options()
        options.add_options([Option(describe(g), id=str(g.id)) for g in self._games])
        options.display = bool(self._games)
        self.query_one("#empty", Static).update("" if self._games else EMPTY)
        if self._games:
            options.highlighted = 0
            options.focus()

    def _selected(self) -> GameSummary | None:
        index = self.query_one("#games", OptionList).highlighted
        return self._games[index] if index is not None and index < len(self._games) else None

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        from .play import PlayScreen  # noqa: PLC0415 - screens refer to each other

        game = self._games[event.option_index]
        self.app.push_screen(PlayScreen(game.id, game.title))

    def _ask(self, text: str) -> None:
        self.query_one("#confirm", Static).update(text)

    def action_new(self) -> None:
        from .new_game import NewGameScreen  # noqa: PLC0415

        if self._pending_archive is not None:  # "n" answers the archive question
            self._pending_archive = None
            self._ask("")
            return
        self.app.push_screen(NewGameScreen())

    def action_archive(self) -> None:
        game = self._selected()
        if game is not None:
            self._pending_archive = game
            self._ask(f"Archive “{game.title}”? y / n")

    def action_confirm(self) -> None:
        game, self._pending_archive = self._pending_archive, None
        self._ask("")
        if game is not None:
            self.run_worker(self._archive(game), exclusive=True)

    async def _archive(self, game: GameSummary) -> None:
        try:
            await self.tw.api().archive_game(game.id)
        except ApiError as e:
            self.show_error(str(e))
        await self._load()

    def action_logout(self) -> None:
        self.run_worker(self._logout(), exclusive=True)

    async def _logout(self) -> None:
        from .login import LoginScreen  # noqa: PLC0415

        with contextlib.suppress(ApiError):  # logging out locally is what matters
            await self.tw.api().logout()
        self.tw.services.store.forget_token()
        self.app.call_later(self.app.switch_screen, LoginScreen())
