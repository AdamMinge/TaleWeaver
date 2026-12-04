"""The read-only data browser."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from taleweaver_server.domain.errors import (
    NotFoundError,
)

from ._common import (
    Session,
    _page_number,
    _services,
    _uuid,
    not_found,
    page,
    require_csrf,
)

router = APIRouter(dependencies=[Depends(require_csrf)])


@router.get("/data")
async def data_index(request: Request, session: Session) -> HTMLResponse:
    tables = _services(request).browse_data.tables(session.user)
    return page(request, "data.html", session, tables=tables)


@router.get("/data/{name}")
async def data_table(request: Request, session: Session, name: str) -> HTMLResponse:
    query = request.query_params
    game_id = _uuid(query.get("game", ""))
    number = _page_number(query.get("page"))
    try:
        found = await _services(request).browse_data.execute(session.user, name, game_id, number)
    except NotFoundError:
        return not_found(request, session, "No such table.")
    return page(request, "data_table.html", session, found=found)


# --- packs -------------------------------------------------------------------------------
