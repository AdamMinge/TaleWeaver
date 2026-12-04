"""The admin routes. Pages are server-rendered; forms post and redirect (POST-redirect-GET).

Every POST but the sign-in checks the session's CSRF token before anything else.
"""

import base64
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from taleweaver_server.domain.errors import (
    DomainError,
    NotFoundError,
    TooManyAttemptsError,
    UnauthorizedError,
)
from taleweaver_server.domain.models import UserRole
from taleweaver_server.entrypoints.wiring import Services

from .session import COOKIE, LOGIN, PATH, AdminSession, admin_session, check_csrf

WRONG = "Wrong username or password."
NO_GAME = "No such game."
ADMINS_ONLY = "Admins only."

HERE = Path(__file__).parent
STATIC_DIR = HERE / "static"
templates = Jinja2Templates(directory=HERE / "templates")
router = APIRouter()
Session = Annotated[AdminSession, Depends(admin_session)]
CsrfField = Annotated[str | None, Form()]


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


FLASH = "tw_flash"  # one message for the next page, never in a URL (it could be forged)
FLASH_SECONDS = 60


def _read_flash(request: Request) -> tuple[str, str]:
    """(done, problem) left by the previous request, if any."""
    raw = request.cookies.get(FLASH, "")
    try:
        data = json.loads(base64.urlsafe_b64decode(raw.encode()).decode()) if raw else {}
    except (ValueError, UnicodeDecodeError):
        return "", ""
    return str(data.get("done", ""))[:300], str(data.get("error", ""))[:300]


def page(request: Request, name: str, session: AdminSession | None, **context: Any) -> HTMLResponse:
    done, problem = _read_flash(request) if session else ("", "")
    response = templates.TemplateResponse(
        request, name, {"session": session, "done": done, "problem": problem, **context}
    )
    if FLASH in request.cookies:
        response.delete_cookie(FLASH, path=PATH)
    return response


@router.get("/login")
async def login_form(request: Request) -> HTMLResponse:
    return page(request, "login.html", None, error="")


@router.post("/login", response_model=None)
async def login(
    request: Request, username: Annotated[str, Form()], password: Annotated[str, Form()]
) -> Response:
    services = _services(request)
    try:
        user, raw = await services.login.execute(username, password)
    except UnauthorizedError:
        return page(request, "login.html", None, error=WRONG)
    except TooManyAttemptsError as e:
        return page(request, "login.html", None, error=str(e))
    if user.role != UserRole.ADMIN:
        await services.logout.execute(raw)  # a player's session is no use here
        return page(request, "login.html", None, error=ADMINS_ONLY)
    response = RedirectResponse(PATH, status_code=303)
    response.set_cookie(
        COOKIE,
        raw,
        httponly=True,
        samesite="strict",
        path=PATH,
        secure=request.app.state.settings.environment == "prod",
    )
    return response


@router.post("/logout")
async def logout(request: Request, session: Session, csrf: CsrfField = None) -> RedirectResponse:
    check_csrf(session, csrf)
    await _services(request).logout.execute(session.token)
    response = RedirectResponse(LOGIN, status_code=303)
    response.delete_cookie(COOKIE, path=PATH)
    return response


@router.get("")
async def dashboard(request: Request, session: Session) -> HTMLResponse:
    view = await _services(request).dashboard.execute(session.user)
    return page(request, "dashboard.html", session, view=view)


# --- users ------------------------------------------------------------------------------

AUDIT_PAGE = 50
ROLES = {"player": UserRole.PLAYER, "admin": UserRole.ADMIN}


def back(path: str, *, done: str = "", error: str = "") -> RedirectResponse:
    """Back to a page, with a message for it in a short-lived cookie (shown escaped)."""
    response = RedirectResponse(path, status_code=303)
    if done or error:
        message = json.dumps({"done": done, "error": error}).encode()
        response.set_cookie(
            FLASH,
            base64.urlsafe_b64encode(message).decode(),
            max_age=FLASH_SECONDS,
            httponly=True,
            samesite="strict",
            path=PATH,
        )
    return response


def _user_path(username: str) -> str:
    return f"{PATH}/users/{quote(username, safe='')}"


def _amount(text: str) -> Decimal | None:
    """A limit from a form: blank means the server's default."""
    if not text.strip():
        return None
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise DomainError(f"{text.strip()[:20]!r} isn't an amount.") from None
    if not value.is_finite():
        raise DomainError(f"{text.strip()[:20]!r} isn't an amount.")
    return value


@router.get("/users")
async def users(request: Request, session: Session) -> HTMLResponse:
    rows = await _services(request).list_users.execute(session.user)
    return page(request, "users.html", session, rows=rows)


@router.post("/users")
async def create_user(  # noqa: PLR0913, PLR0917 - the form's fields
    request: Request,
    session: Session,
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
    role: Annotated[str, Form()] = "player",
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        made = await _services(request).create_user.execute(
            session.user, username, password, ROLES.get(role, UserRole.PLAYER)
        )
    except DomainError as e:
        return back(f"{PATH}/users", error=str(e))
    return back(f"{PATH}/users", done=f"Created {made.username}.")


@router.post("/invites")
async def invite(
    request: Request,
    session: Session,
    role: Annotated[str, Form()] = "player",
    csrf: CsrfField = None,
) -> HTMLResponse:
    """The code is shown on this page once: no redirect, so it is never in a URL."""
    check_csrf(session, csrf)
    chosen = ROLES.get(role, UserRole.PLAYER)
    code, expires = await _services(request).create_invite.execute(session.user.id, chosen)
    return page(request, "invite.html", session, code=code, expires=expires, role=chosen.value)


@router.get("/users/{username}")
async def user_page(request: Request, session: Session, username: str) -> Response:
    try:
        detail = await _services(request).user_detail.execute(session.user, username)
    except DomainError as e:
        return back(f"{PATH}/users", error=str(e))
    return page(request, "user.html", session, detail=detail)


@router.post("/users/{username}/limits")
async def set_limits(  # noqa: PLR0913, PLR0917 - the form's fields
    request: Request,
    session: Session,
    username: str,
    daily: Annotated[str, Form()] = "",
    monthly: Annotated[str, Form()] = "",
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        await _services(request).set_limits.execute(
            session.user, username, _amount(daily), _amount(monthly)
        )
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(_user_path(username), done="Limits saved.")


@router.post("/users/{username}/disable")
async def disable(
    request: Request, session: Session, username: str, csrf: CsrfField = None
) -> RedirectResponse:
    return await _set_disabled(request, session, username, csrf, disabled=True)


@router.post("/users/{username}/enable")
async def enable(
    request: Request, session: Session, username: str, csrf: CsrfField = None
) -> RedirectResponse:
    return await _set_disabled(request, session, username, csrf, disabled=False)


async def _set_disabled(
    request: Request, session: AdminSession, username: str, csrf: str | None, *, disabled: bool
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        await _services(request).set_disabled.execute(session.user, username, disabled)
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(_user_path(username), done="Disabled." if disabled else "Enabled.")


@router.post("/users/{username}/password")
async def reset_password(
    request: Request,
    session: Session,
    username: str,
    password: Annotated[str, Form()],
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        await _services(request).reset_password.execute(session.user, username, password)
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(_user_path(username), done="Password reset; they were signed out everywhere.")


# --- the audit log ---------------------------------------------------------------------


MAX_PAGE = 10_000


def _page_number(text: str | None) -> int:
    """A page number from the query: anything odd is the first page."""
    try:
        return min(MAX_PAGE, max(1, int(text or "1")))
    except ValueError:
        return 1


@router.get("/audit")
async def audit(request: Request, session: Session) -> HTMLResponse:
    number = _page_number(request.query_params.get("page"))
    services = _services(request)
    entries = await services.audit_log.execute(
        session.user, AUDIT_PAGE + 1, (number - 1) * AUDIT_PAGE
    )
    names = {r.user.id: r.user.username for r in await services.list_users.execute(session.user)}
    return page(
        request,
        "audit.html",
        session,
        entries=entries[:AUDIT_PAGE],
        names=names,
        number=number,
        more=len(entries) > AUDIT_PAGE,
    )


# --- the games inspector ---------------------------------------------------------------

STATUSES = ("", "active", "ended", "archived")


def _uuid(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None


def not_found(request: Request, session: AdminSession, message: str) -> HTMLResponse:
    response = page(request, "forbidden.html", session, message=message)
    response.status_code = 404
    return response


def _pretty(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, default=str)


@router.get("/games")
async def games(request: Request, session: Session) -> HTMLResponse:
    query = request.query_params
    status = query.get("status", "")
    status = status if status in STATUSES else ""
    owner, text = query.get("owner", "")[:64], query.get("q", "")[:100]
    number = _page_number(query.get("page"))
    found = await _services(request).search_games.execute(session.user, status, owner, text, number)
    return page(
        request,
        "games.html",
        session,
        found=found,
        status=status,
        owner=owner,
        q=text,
        number=number,
        statuses=STATUSES,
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
    return page(
        request,
        "game.html",
        session,
        seen=seen,
        turns=turns,
        story_page=_page_number(query.get("story")),
        turn_page=_page_number(query.get("turns")),
    )


@router.post("/games/{game_id}/archive")
async def archive_game(
    request: Request, session: Session, game_id: str, csrf: CsrfField = None
) -> Response:
    check_csrf(session, csrf)
    wanted = _uuid(game_id)
    if wanted is None:
        return not_found(request, session, NO_GAME)
    try:
        await _services(request).archive_game_admin.execute(session.user, wanted)
    except NotFoundError:
        return not_found(request, session, NO_GAME)
    return back(f"{PATH}/games/{wanted}", done="Archived.")


@router.post("/games/{game_id}/models")
async def set_game_models(  # noqa: PLR0913, PLR0917 - the form's fields
    request: Request,
    session: Session,
    game_id: str,
    main: Annotated[str, Form()] = "",
    cheap: Annotated[str, Form()] = "",
    csrf: CsrfField = None,
) -> Response:
    check_csrf(session, csrf)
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
    csrf: CsrfField = None,
) -> Response:
    check_csrf(session, csrf)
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

UPLOAD_CAP = 5 * 1024 * 1024
NO_VERSION = "No such pack version."


@router.get("/packs")
async def packs(request: Request, session: Session) -> HTMLResponse:
    services = _services(request)
    rows = await services.pack_versions.execute(session.user)
    default = services.live.snapshot.default_pack
    return page(request, "packs.html", session, rows=rows, default=default)


@router.get("/packs/{pack_id}")
async def pack(request: Request, session: Session, pack_id: str) -> HTMLResponse:
    rows = await _services(request).pack_versions.execute(session.user, pack_id[:64])
    if not rows:
        return not_found(request, session, "No such pack.")
    default = _services(request).live.snapshot.default_pack
    return page(request, "pack.html", session, row=rows[0], default=default)


@router.post("/packs/default/clear")
async def clear_default_pack(
    request: Request, session: Session, csrf: CsrfField = None
) -> Response:
    check_csrf(session, csrf)
    await _services(request).set_default_pack.execute(session.user, "")
    return back(f"{PATH}/packs", done="No pack is the default now.")


@router.post("/packs/{pack_id}/default")
async def make_default_pack(
    request: Request, session: Session, pack_id: str, csrf: CsrfField = None
) -> Response:
    check_csrf(session, csrf)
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
    file: Annotated[UploadFile, File()],
    csrf: CsrfField = None,
) -> Response:
    check_csrf(session, csrf)
    data = await file.read(UPLOAD_CAP + 1)  # one byte over the cap is enough to refuse
    try:
        report = await _services(request).upload_pack.execute(session.user, data)
    except DomainError as e:
        return back(f"{PATH}/packs", error=str(e))
    return page(request, "pack_report.html", session, report=report)


@router.post("/packs/versions/{version_id}/publish")
async def publish_draft(
    request: Request, session: Session, version_id: str, csrf: CsrfField = None
) -> Response:
    check_csrf(session, csrf)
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
async def discard_draft(
    request: Request, session: Session, version_id: str, csrf: CsrfField = None
) -> Response:
    check_csrf(session, csrf)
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

SETTINGS = f"{PATH}/settings"
FormText = Annotated[str, Form()]


def _whole(text: str) -> int:
    try:
        return int(text.strip())
    except ValueError:
        raise DomainError(f"{text.strip()[:20]!r} isn't a whole number.") from None


@router.get("/settings")
async def settings_page(request: Request, session: Session) -> HTMLResponse:
    view = await _services(request).settings_view.execute(session.user)
    return page(request, "settings.html", session, view=view)


@router.post("/settings/models")
async def save_models(
    request: Request,
    session: Session,
    main: FormText = "",
    cheap: FormText = "",
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        await _services(request).save_models.execute(session.user, main, cheap)
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    return back(SETTINGS, done="Models saved.")


@router.post("/settings/prices")
async def save_prices(  # noqa: PLR0913, PLR0917 - the form's fields
    request: Request,
    session: Session,
    model: FormText = "",
    input: FormText = "",
    output: FormText = "",
    cache_read: FormText = "",
    cache_write: FormText = "",
    remove: FormText = "",
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    texts = None if remove else (input, output, cache_read, cache_write)
    try:
        await _services(request).save_prices.execute(session.user, model, texts)
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    name = model.strip()[:60]
    return back(
        SETTINGS, done=f"Override removed for {name}." if remove else f"Prices saved for {name}."
    )


@router.post("/settings/limits")
async def save_default_limits(
    request: Request,
    session: Session,
    daily: FormText = "",
    monthly: FormText = "",
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        await _services(request).save_default_limits.execute(
            session.user, _amount(daily), _amount(monthly)
        )
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    return back(SETTINGS, done="Default limits saved.")


@router.post("/settings/memory")
async def save_memory(
    request: Request,
    session: Session,
    window: FormText = "",
    idle_minutes: FormText = "",
    csrf: CsrfField = None,
) -> RedirectResponse:
    check_csrf(session, csrf)
    try:
        await _services(request).save_memory.execute(
            session.user, _whole(window), _whole(idle_minutes)
        )
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    return back(SETTINGS, done="Memory cadence saved.")
