"""Pictures: a pack's (any player) and a game's (its owner or an admin).

200 with the WebP once made; 202 with Retry-After while it's being made (asking queues
it); 404 for anything else, including pictures switched off.
"""

from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from taleweaver_server.application.pictures.showing import Queued
from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.pictures import PictureData, PictureKey

from .deps import ServicesDep, UserDep

router = APIRouter()

RETRY_SECONDS = "5"
NO_PICTURE = "picture"


def _answer(request: Request, found: PictureData | Queued | None, what: str) -> Response:
    if found is None:
        raise NotFoundError(NO_PICTURE, what)
    if isinstance(found, Queued):
        return Response(
            status_code=status.HTTP_202_ACCEPTED, headers={"Retry-After": RETRY_SECONDS}
        )
    picture, data = found
    etag = f'"{picture.style_hash}-{picture.remakes}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(data, media_type="image/webp", headers=headers)


def _key(scope: str, owner: str, kind: str, subject: str) -> PictureKey:
    try:
        return PictureKey.of(scope, owner, kind, subject)
    except ValueError:
        raise NotFoundError(NO_PICTURE, f"{kind}/{subject}") from None


@router.get("/packs/{pack_id}/pictures/{kind}/{subject}")
async def pack_picture(  # noqa: PLR0913, PLR0917 - the path's three parts, and who asks
    pack_id: str, kind: str, subject: str, request: Request, user: UserDep, services: ServicesDep
) -> Response:
    key = _key("pack", pack_id, kind, subject)
    return _answer(request, await services.pictures.show.execute(user, key), key.text)


@router.get("/games/{game_id}/pictures/{kind}/{subject}")
async def game_picture(  # noqa: PLR0913, PLR0917 - the path's three parts, and who asks
    game_id: UUID, kind: str, subject: str, request: Request, user: UserDep, services: ServicesDep
) -> Response:
    key = _key("game", str(game_id), kind, subject)
    return _answer(request, await services.pictures.show.execute(user, key), f"{kind}/{subject}")
