"""The data browser: read-only pages of the allowed tables, scoped by game."""

from dataclasses import dataclass
from uuid import UUID

from taleweaver_server.domain.browse import ALLOWED, BrowsePage, BrowseTable, table_named
from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import User
from taleweaver_server.domain.ports import UnitOfWorkFactory

from .admin import require_admin

ROWS_PAGE = 50


@dataclass(frozen=True)
class DataPage:
    table: BrowseTable
    page: BrowsePage
    game_id: UUID | None
    number: int


class BrowseData:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    def tables(self, admin: User) -> tuple[BrowseTable, ...]:
        require_admin(admin)
        return ALLOWED

    async def execute(self, admin: User, name: str, game_id: UUID | None, number: int) -> DataPage:
        require_admin(admin)
        table = table_named(name)
        if table is None:
            raise NotFoundError("table", name)
        scope = game_id if table.scope is not None else None
        async with self._uow_factory() as uow:
            page = await uow.browse.rows(table, scope, ROWS_PAGE, (max(1, number) - 1) * ROWS_PAGE)
        return DataPage(table, page, scope, number)
