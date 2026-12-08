"""Signing in and out, and the dashboard."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from taleweaver_server.application.accounts import ADMIN_LIFETIME
from taleweaver_server.domain.errors import (
    TooManyAttemptsError,
    UnauthorizedError,
)
from taleweaver_server.domain.models import UserRole

from ...api.deps import client_address
from ..session import COOKIE, LOGIN, PATH
from ._common import (
    ADMINS_ONLY,
    WRONG,
    Session,
    _services,
    page,
    require_csrf,
)

public = APIRouter()  # the sign-in: no session yet, so no CSRF token
router = APIRouter(dependencies=[Depends(require_csrf)])


@public.get("/login")
async def login_form(request: Request) -> HTMLResponse:
    return page(request, "login.html", None, error="")


@public.post("/login", response_model=None)
async def login(
    request: Request, username: Annotated[str, Form()], password: Annotated[str, Form()]
) -> Response:
    services = _services(request)
    try:
        user, raw = await services.login.execute(
            username, password, client=client_address(request), scope="admin"
        )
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
        max_age=int(ADMIN_LIFETIME.total_seconds()),
        secure=request.app.state.settings.environment == "prod",
    )
    return response


@router.post("/logout")
async def logout(request: Request, session: Session) -> RedirectResponse:
    await _services(request).logout.execute(session.token)
    response = RedirectResponse(LOGIN, status_code=303)
    response.delete_cookie(COOKIE, path=PATH)
    return response


@router.get("")
async def dashboard(request: Request, session: Session) -> HTMLResponse:
    services = _services(request)
    view = await services.dashboard.execute(session.user)
    images = await services.pictures.admin.status(session.user)
    return page(request, "dashboard.html", session, view=view, images=images)


# --- users ------------------------------------------------------------------------------
