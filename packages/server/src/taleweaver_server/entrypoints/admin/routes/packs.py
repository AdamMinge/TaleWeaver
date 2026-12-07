"""Packs: upload, publish, discard, browse, export, the default."""

from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from taleweaver_server.domain.errors import (
    DomainError,
    NotFoundError,
)

from ..session import PATH
from ._common import (
    Session,
    _services,
    _uuid,
    back,
    not_found,
    page,
    require_csrf,
)

router = APIRouter(dependencies=[Depends(require_csrf)])

UPLOAD_CAP = 5 * 1024 * 1024
NO_VERSION = "No such pack version."
NO_FILE = "Choose a zip file to upload."


@router.get("/packs")
async def packs(request: Request, session: Session) -> HTMLResponse:
    services = _services(request)
    rows = await services.pack_versions.execute(session.user)
    default = services.live.snapshot.default_pack
    return page(request, "packs.html", session, rows=rows, default=default)


@router.get("/packs/{pack_id}")
async def pack(request: Request, session: Session, pack_id: str) -> HTMLResponse:
    services = _services(request)
    rows = await services.pack_versions.execute(session.user, pack_id[:64])
    if not rows:
        return not_found(request, session, "No such pack.")
    default = services.live.snapshot.default_pack
    pictures = None
    if services.pictures.on:
        with suppress(NotFoundError):  # nothing published yet: no pictures to count
            pictures = await services.pictures.admin.pack(session.user, pack_id[:64])
    return page(request, "pack.html", session, row=rows[0], default=default, pictures=pictures)


@router.post("/packs/default/clear")
async def clear_default_pack(request: Request, session: Session) -> Response:
    await _services(request).set_default_pack.execute(session.user, "")
    return back(f"{PATH}/packs", done="No pack is the default now.")


@router.post("/packs/{pack_id}/default")
async def make_default_pack(request: Request, session: Session, pack_id: str) -> Response:
    try:
        await _services(request).set_default_pack.execute(session.user, pack_id[:64])
    except DomainError as e:
        return back(f"{PATH}/packs", error=str(e))
    return back(f"{PATH}/packs", done=f"{pack_id[:64]} is now the default pack.")


@router.get("/packs/versions/{version_id}/entries")
async def pack_entries(
    request: Request, session: Session, version_id: str, kind: str = ""
) -> HTMLResponse:
    wanted = _uuid(version_id)
    if wanted is None:
        return not_found(request, session, NO_VERSION)
    try:
        entries = await _services(request).browse_entries.execute(session.user, wanted, kind[:32])
    except NotFoundError:
        return not_found(request, session, NO_VERSION)
    return page(request, "pack_entries.html", session, page=entries)


@router.post("/packs/upload")
async def upload_pack(
    request: Request,
    session: Session,
    file: Annotated[UploadFile | None, File()] = None,
) -> Response:
    if file is None or not file.filename:
        return back(f"{PATH}/packs", error=NO_FILE)
    data = await file.read(UPLOAD_CAP + 1)  # one byte over the cap is enough to refuse
    try:
        report = await _services(request).upload_pack.execute(session.user, data)
    except DomainError as e:
        return back(f"{PATH}/packs", error=str(e))
    return page(request, "pack_report.html", session, report=report)


@router.post("/packs/versions/{version_id}/publish")
async def publish_draft(request: Request, session: Session, version_id: str) -> Response:
    wanted = _uuid(version_id)
    if wanted is None:
        return not_found(request, session, NO_VERSION)
    try:
        report = await _services(request).publish_draft.execute(session.user, wanted)
    except NotFoundError:
        return not_found(request, session, NO_VERSION)
    except DomainError as e:
        return back(f"{PATH}/packs", error=str(e))
    if not report.ok:
        return page(request, "pack_report.html", session, report=report)
    version = report.version
    assert version is not None
    return back(f"{PATH}/packs", done=f"Published {version.pack_id} r{version.revision}.")


@router.post("/packs/versions/{version_id}/discard")
async def discard_draft(request: Request, session: Session, version_id: str) -> Response:
    wanted = _uuid(version_id)
    if wanted is None:
        return not_found(request, session, NO_VERSION)
    try:
        await _services(request).discard_draft.execute(session.user, wanted)
    except NotFoundError:
        return not_found(request, session, NO_VERSION)
    except DomainError as e:
        return back(f"{PATH}/packs", error=str(e))
    return back(f"{PATH}/packs", done="Draft discarded.")


@router.get("/packs/versions/{version_id}/export")
async def export_version(request: Request, session: Session, version_id: str) -> Response:
    wanted = _uuid(version_id)
    if wanted is None:
        return not_found(request, session, NO_VERSION)
    try:
        name, data = await _services(request).export_version.execute(session.user, wanted)
    except NotFoundError:
        return not_found(request, session, NO_VERSION)
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# --- settings ----------------------------------------------------------------------------
