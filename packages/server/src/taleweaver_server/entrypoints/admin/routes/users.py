"""Users, invites, limits, passwords and the audit log."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from taleweaver_server.domain.errors import (
    DomainError,
)
from taleweaver_server.domain.models import UserRole, UserSort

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

ROLES = {"player": UserRole.PLAYER, "admin": UserRole.ADMIN}
SORTS: dict[str, UserSort] = {"name": "name", "newest": "newest", "oldest": "oldest"}
TYPE_THE_NAME = "Type their username to delete them."


def _user_path(username: str) -> str:
    return f"{PATH}/users/{quote(username, safe='')}"


@router.get("/users")
async def users(request: Request, session: Session) -> HTMLResponse:
    query = request.query_params
    text, role = query.get("q", "")[:64], query.get("role", "")
    sort = SORTS.get(query.get("sort", ""), "name")
    found = await _services(request).list_users.execute(
        session.user,
        text=text,
        role=ROLES.get(role),
        sort=sort,
        page=_page_number(query.get("page")),
    )
    role = role if role in ROLES else ""
    return page(request, "users.html", session, found=found, q=text, role=role, sort=sort)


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


@router.post("/users/{username}/role")
async def change_role(
    request: Request, session: Session, username: str, role: Annotated[str, Form()] = ""
) -> RedirectResponse:
    chosen = ROLES.get(role)
    try:
        if chosen is None:
            raise DomainError("Choose player or admin.")
        await _services(request).office.change_role.execute(session.user, username, chosen)
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    article = "an" if chosen == UserRole.ADMIN else "a"
    return back(_user_path(username), done=f"{username} is now {article} {chosen.value}.")


@router.post("/users/{username}/sign-out")
async def sign_out(request: Request, session: Session, username: str) -> RedirectResponse:
    try:
        await _services(request).office.sign_out.execute(session.user, username)
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(_user_path(username), done="Signed out everywhere.")


@router.get("/users/{username}/delete")
async def delete_user_form(request: Request, session: Session, username: str) -> Response:
    try:
        detail = await _services(request).user_detail.execute(session.user, username)
    except DomainError as e:
        return back(f"{PATH}/users", error=str(e))
    return page(request, "delete_user.html", session, detail=detail)


@router.post("/users/{username}/delete")
async def delete_user(
    request: Request, session: Session, username: str, confirm: Annotated[str, Form()] = ""
) -> RedirectResponse:
    if confirm != username:
        return back(f"{_user_path(username)}/delete", error=TYPE_THE_NAME)
    try:
        await _services(request).office.delete_user.execute(session.user, username)
    except DomainError as e:
        return back(_user_path(username), error=str(e))
    return back(f"{PATH}/users", done=f"Deleted {username}.")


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
    log = await _services(request).audit_log.execute(session.user, number)
    return page(request, "audit.html", session, log=log)


# --- the games inspector ---------------------------------------------------------------
