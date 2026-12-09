"""The games inspector: list, inspect, archive, models, delete, export."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from taleweaver_server.domain.errors import (
    DomainError,
    NotFoundError,
)
from taleweaver_server.domain.models import GameSort

from ..session import PATH
from ._common import (
    NO_GAME,
    Session,
    _page_number,
    _pretty,
    _services,
    _uuid,
    back,
    not_found,
    page,
    require_csrf,
)

router = APIRouter(dependencies=[Depends(require_csrf)])

STATUSES = ("", "active", "ended", "archived")
SORTS: dict[str, GameSort] = {"recent": "recent", "oldest": "oldest", "title": "title"}


@router.get("/games")
async def games(request: Request, session: Session) -> HTMLResponse:
    query = request.query_params
    status = query.get("status", "")
    status = status if status in STATUSES else ""
    owner, text = query.get("owner", "")[:64], query.get("q", "")[:100]
    sort = SORTS.get(query.get("sort", ""), "recent")
    found = await _services(request).search_games.execute(
        session.user, status, owner, text, _page_number(query.get("page")), sort=sort
    )
    return page(
        request,
        "games.html",
        session,
        found=found,
        status=status,
        owner=owner,
        q=text,
        sort=sort,
        statuses=STATUSES,
        sorts=SORTS,
    )


@router.get("/games/{game_id}")
async def game(request: Request, session: Session, game_id: str) -> HTMLResponse:
    wanted = _uuid(game_id)
    query = request.query_params
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        seen = await _services(request).inspect_game.execute(
            session.user, wanted, _page_number(query.get("story")), _page_number(query.get("turns"))
        )
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    turns = [
        (
            t,
            _pretty([p.model_dump(mode="json") for p in t.plans]),
            _pretty([r.model_dump(mode="json") for r in t.results]),
        )
        for t in seen.turns
    ]
    services = _services(request)
    pictures = services.pictures
    await services.model_choices.refresh()
    return page(
        request,
        "game.html",
        session,
        choices=services.model_choices.groups(),
        pictures=await pictures.admin.game(session.user, wanted) if pictures.on else None,
        seen=seen,
        turns=turns,
        story_page=_page_number(query.get("story")),
        turn_page=_page_number(query.get("turns")),
    )


@router.post("/games/{game_id}/archive")
async def archive_game(request: Request, session: Session, game_id: str) -> Response:
    wanted = _uuid(game_id)
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        await _services(request).archive_game_admin.execute(session.user, wanted)
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    return back(f"{PATH}/games/{wanted}", done="Archived.")


@router.post("/games/{game_id}/models")
async def set_game_models(
    request: Request,
    session: Session,
    game_id: str,
    main: Annotated[str, Form()] = "",
    cheap: Annotated[str, Form()] = "",
) -> Response:
    wanted = _uuid(game_id)
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        await _services(request).set_game_models.execute(session.user, wanted, main, cheap)
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    except DomainError as e:
        return back(f"{PATH}/games/{wanted}", error=str(e))
    return back(f"{PATH}/games/{wanted}", done="Models saved for this game.")


@router.get("/games/{game_id}/delete")
async def delete_form(request: Request, session: Session, game_id: str) -> HTMLResponse:
    wanted = _uuid(game_id)
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        seen = await _services(request).inspect_game.execute(session.user, wanted, 1, 1)
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    return page(request, "delete_game.html", session, seen=seen)


@router.post("/games/{game_id}/delete")
async def delete_game(
    request: Request,
    session: Session,
    game_id: str,
    title: Annotated[str, Form()] = "",
) -> Response:
    wanted = _uuid(game_id)
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        gone = await _services(request).delete_game.execute(session.user, wanted, title)
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    except DomainError as e:
        return back(f"{PATH}/games/{wanted}/delete", error=str(e))
    return back(f"{PATH}/games", done=f"Deleted {gone}.")


@router.get("/games/{game_id}/export")
async def export_game(request: Request, session: Session, game_id: str) -> Response:
    wanted = _uuid(game_id)
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        bundle = await _services(request).export_game.execute(session.user, wanted)
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    filename = f"taleweaver-game-{wanted}.json"
    return JSONResponse(
        bundle, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


# --- the data browser ------------------------------------------------------------------
