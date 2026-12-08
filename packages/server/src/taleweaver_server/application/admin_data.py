"""The data browser: read-only pages of the allowed tables, grouped and counted, searched,
scoped by game, newest or oldest first, shown as a table or as cards."""

from dataclasses import dataclass, field
from typing import Final, Literal
from uuid import UUID

from taleweaver_server.domain.browse import ALLOWED, BrowsePage, BrowseTable, table_named
from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import User
from taleweaver_server.domain.ports import UnitOfWork, UnitOfWorkFactory

from .admin import require_admin
from .paging import Paging, page_of

ROWS_PAGE: Final = 50
GAME_CHOICES: Final = 100  # the most recently played games offered to scope by
SEARCH_CAP: Final = 100

View = Literal["", "table", "cards"]  # "": the table's own


@dataclass(frozen=True)
class TableSummary:
    table: BrowseTable
    rows: int


@dataclass(frozen=True)
class GameChoice:
    id: UUID
    title: str


@dataclass(frozen=True)
class DataPage:
    table: BrowseTable
    page: BrowsePage
    game_id: UUID | None
    paging: Paging
    text: str
    oldest: bool
    cards: bool  # shown as cards (else as a table)
    games: list[GameChoice]  # to scope by: the most recently played, the scoped one included
    titles: dict[str, str] = field(default_factory=dict)  # a game id on this page -> its title

    @property
    def game_columns(self) -> frozenset[str]:
        """The columns that hold a game's id."""
        names = {self.table.scope} if self.table.scope else set()
        return frozenset({*names, "game_id"} & set(self.table.columns))


async def _games(uow: UnitOfWork, scoped: UUID | None) -> list[GameChoice]:
    games = await uow.games.recent(GAME_CHOICES)
    missing = scoped is not None and all(g.id != scoped for g in games)
    if missing and scoped is not None and (found := await uow.games.get(scoped)) is not None:
        games = [found, *games]
    return [GameChoice(g.id, g.title) for g in games]


async def _titles(uow: UnitOfWork, page: BrowsePage, columns: frozenset[str]) -> dict[str, str]:
    at = [page.columns.index(c) for c in columns]
    ids = {row[i].text for row in page.rows for i in at if row[i].kind == "id"}
    titles = {}
    for text in sorted(ids):
        if (game := await uow.games.get(UUID(text))) is not None:
            titles[text] = game.title
    return titles


class BrowseData:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def tables(self, admin: User) -> list[TableSummary]:
        """Every allowed table with its number of rows."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            return [TableSummary(t, await uow.browse.count(t, None)) for t in ALLOWED]

    async def execute(  # noqa: PLR0913 - the table, its filters, the page and the view
        self,
        admin: User,
        name: str,
        game_id: UUID | None,
        number: int,
        *,
        text: str = "",
        oldest: bool = False,
        view: View = "",
    ) -> DataPage:
        require_admin(admin)
        table = table_named(name)
        if table is None:
            raise NotFoundError("table", name)
        scope = game_id if table.scope is not None else None
        text = text.strip()[:SEARCH_CAP]
        async with self._uow_factory() as uow:
            total = await uow.browse.count(table, scope, text=text)
            paging = page_of(number, total, ROWS_PAGE)
            page = await uow.browse.rows(
                table, scope, paging.size, paging.offset, text=text, oldest=oldest
            )
            games = await _games(uow, scope) if table.scope is not None else []
            found = DataPage(table, page, scope, paging, text, oldest, False, games)
            titles = await _titles(uow, page, found.game_columns)
        cards = view == "cards" or (view == "" and table.cards)
        return DataPage(table, page, scope, paging, text, oldest, cards, games, titles)
