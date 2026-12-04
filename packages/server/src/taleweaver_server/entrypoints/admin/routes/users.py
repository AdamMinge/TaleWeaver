"""Users, invites, limits, passwords and the audit log."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from taleweaver_server.domain.errors import (
    DomainError,
)
from taleweaver_server.domain.models import UserRole

from ..session import PATH, AdminSession
from ._common import (
    Session,
    _amount,
    _page_number,
    _services,
    back,
    page,
    require_csrf,
)

router = APIRouter(dependencies=[Depends(require_csrf)])

AUDIT_PAGE = 50
ROLES = {"player": UserRole.PLAYER, "admin": UserRole.ADMIN}


def _user_path(username: str) -> str:
    return f"{PATH}/users/{quote(username, safe='')}"


@router.get("/users")
async def users(request: Request, session: Session) -> HTMLResponse:
    rows = await _services(request).list_users.execute(session.user)
    return page(request, "users.html", session, rows=rows)


@router.post("/users")
async def create_user(
    request: Request,
    session: Session,
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
    role: Annotated[str, Form()] = "player",
) -> RedirectResponse:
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
) -> HTMLResponse:
    """The code is shown on this page once: no redirect, so it is never in a URL."""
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
async def set_limits(
    request: Request,
    session: Session,
    username: str,
    daily: Annotated[str, Form()] = "",
    monthly: Annotated[str, Form()] = "",
) -> RedirectResponse:
    try:
        await _services(request).set_limits.execute(
            session.user, username, _amount(daily), _amount(monthly)
        )
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(_user_path(username), done="Limits saved.")


@router.post("/users/{username}/disable")
async def disable(request: Request, session: Session, username: str) -> RedirectResponse:
    return await _set_disabled(request, session, username, disabled=True)


@router.post("/users/{username}/enable")
async def enable(request: Request, session: Session, username: str) -> RedirectResponse:
    return await _set_disabled(request, session, username, disabled=False)


async def _set_disabled(
    request: Request, session: AdminSession, username: str, *, disabled: bool
) -> RedirectResponse:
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
) -> RedirectResponse:
    try:
        await _services(request).reset_password.execute(session.user, username, password)
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(_user_path(username), done="Password reset; they were signed out everywhere.")


# --- the audit log ---------------------------------------------------------------------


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
