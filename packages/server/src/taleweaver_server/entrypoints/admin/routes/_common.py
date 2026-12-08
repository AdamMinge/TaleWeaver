"""What every admin area shares: templates, flash messages, redirects, the CSRF check."""

import base64
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlencode
from uuid import UUID

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.entrypoints.wiring import Services

from ..session import PATH, AdminSession, admin_session, check_csrf

WRONG = "Wrong username or password."
NO_GAME = "No such game."
ADMINS_ONLY = "Admins only."

HERE = Path(__file__).parent.parent  # entrypoints/admin
STATIC_DIR = HERE / "static"
templates = Jinja2Templates(directory=HERE / "templates")
Session = Annotated[AdminSession, Depends(admin_session)]


def url_with(request: Request, **changes: Any) -> str:
    """This page's address with some query values changed (a blank or None drops one): a
    pager or a sort link keeps every other filter."""
    values = dict(request.query_params)
    for name, value in changes.items():
        if value is None or value == "":
            values.pop(name, None)
        else:
            values[name] = str(value)
    query = urlencode(values)
    return f"{request.url.path}?{query}" if query else request.url.path


templates.env.globals["url_with"] = url_with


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


MAX_PAGE = 10_000


def _page_number(text: str | None) -> int:
    """A page number from the query: anything odd is the first page."""
    try:
        return min(MAX_PAGE, max(1, int(text or "1")))
    except ValueError:
        return 1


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


async def require_csrf(request: Request, session: Session) -> None:
    """Every admin form but the sign-in: the session's CSRF token, before any work (the
    form is parsed once; the route reads the same parsed form)."""
    if request.method == "POST":
        posted = (await request.form()).get("csrf")
        check_csrf(session, posted if isinstance(posted, str) else None)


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
