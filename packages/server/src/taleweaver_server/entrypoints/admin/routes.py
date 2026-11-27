"""The admin routes. Pages are server-rendered; forms post and redirect (POST-redirect-GET).

Every POST but the sign-in checks the session's CSRF token before anything else.
"""

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from taleweaver_server.domain.errors import TooManyAttemptsError, UnauthorizedError
from taleweaver_server.domain.models import UserRole
from taleweaver_server.entrypoints.wiring import Services

from .session import COOKIE, LOGIN, PATH, AdminSession, admin_session, check_csrf

WRONG = "Wrong username or password."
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


def page(request: Request, name: str, session: AdminSession | None, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        name,
        {"session": session, "done": request.query_params.get("done", ""), **context},
    )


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
