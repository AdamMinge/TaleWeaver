"""Pictures: a pack's gallery and batch buttons, one-off remakes, and the bytes for admins.
Shown only when the server makes pictures (an image service is configured)."""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, Response

from taleweaver_server.application.pictures.subjects import ENTRY_TYPES
from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.pictures import PictureKey

from ..session import PATH
from ._common import Session, _page_number, _services, back, not_found, page, require_csrf

router = APIRouter(dependencies=[Depends(require_csrf)])

NO_PICTURES = "Pictures are off: no image service is configured."
NO_PACK = "No published pack by that name."
NO_PICTURE = "No such picture."
KINDS: Final = tuple(ENTRY_TYPES)  # the pack kinds that have pictures
STATES: Final = ("made", "older", "missing", "failed")


@router.get("/packs/{pack_id}/pictures")
async def pack_pictures(
    request: Request, session: Session, pack_id: str, kind: str = "", state: str = ""
) -> HTMLResponse:
    services = _services(request)
    if not services.pictures.on:
        return not_found(request, session, NO_PICTURES)
    kind = kind if kind in KINDS else ""
    state = state if state in STATES else ""
    text = request.query_params.get("q", "")[:64]
    try:
        view = await services.pictures.admin.pack(
            session.user,
            pack_id[:64],
            kind=kind,
            state=state,
            text=text,
            page=_page_number(request.query_params.get("page")),
        )
    except NotFoundError:
        return not_found(request, session, NO_PACK)
    return page(
        request,
        "pack_pictures.html",
        session,
        view=view,
        kind=kind,
        state=state,
        q=text,
        kinds=KINDS,
        states=STATES,
    )


@router.post("/packs/{pack_id}/pictures/{action}")
async def pack_pictures_action(
    request: Request, session: Session, pack_id: str, action: str
) -> Response:
    admin = _services(request).pictures.admin
    pack_id = pack_id[:64]
    if not _services(request).pictures.on:
        return not_found(request, session, NO_PICTURES)
    try:
        if action == "make":
            done = f"Queued {await admin.make_missing(session.user, pack_id)} pictures."
        elif action == "remake-older":
            done = f"Queued {await admin.remake_older(session.user, pack_id)} remakes."
        elif action == "retry":
            done = f"Queued {await admin.retry_failed(session.user, pack_id)} pictures again."
        elif action == "stop":
            done = f"Stopped {await admin.stop(session.user, pack_id)} queued pictures."
        else:
            return not_found(request, session, NO_PICTURE)
    except NotFoundError:
        return not_found(request, session, NO_PACK)
    return back(f"{PATH}/packs/{pack_id}", done=done)


def _home(key: PictureKey) -> str:
    """Where a picture is shown in the admin: its pack's gallery or its game's page."""
    if key.scope == "pack":
        return f"{PATH}/packs/{key.owner}/pictures"
    return f"{PATH}/games/{key.owner}"


def _next(path: str) -> str | None:
    """A page to go back to after a remake: only an admin pack page, never elsewhere."""
    ok = path.startswith(f"{PATH}/packs/") and "//" not in path and "\\" not in path
    return path if ok and path.isprintable() and "?" not in path else None


@router.post("/pictures/remake")
async def remake_picture(
    request: Request,
    session: Session,
    key: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "",
) -> Response:
    if not _services(request).pictures.on:
        return not_found(request, session, NO_PICTURES)
    try:
        await _services(request).pictures.admin.remake(session.user, key[:300])
    except NotFoundError:
        return not_found(request, session, NO_PICTURE)
    home = _next(next[:300]) or _home(PictureKey.parse(key))
    return back(home, done="Queued; reload in a little while.")


@router.get("/pictures/{key:path}")
async def picture(request: Request, session: Session, key: str) -> Response:
    found = await _services(request).pictures.admin.picture(session.user, key[:300])
    if found is None:
        return not_found(request, session, NO_PICTURE)
    return Response(
        found[1], media_type="image/webp", headers={"Cache-Control": "private, no-cache"}
    )
