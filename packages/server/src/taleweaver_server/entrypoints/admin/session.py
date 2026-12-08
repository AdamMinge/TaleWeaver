"""The admin session: an admin-scoped token in a cookie (12 hours idle, a week at most),
admins only, and a CSRF token per session."""

import hashlib
import hmac
from dataclasses import dataclass

from fastapi import Request

from taleweaver_server.domain.errors import UnauthorizedError
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.entrypoints.wiring import Services

COOKIE = "tw_admin"
PATH = "/admin"
LOGIN = "/admin/login"


class NotSignedInError(Exception):
    """No valid admin session: off to the sign-in page."""


class NotAdminError(Exception):
    """Signed in, but not as an admin."""


class BadCsrfError(Exception):
    """A form posted without this session's CSRF token."""


@dataclass(frozen=True)
class AdminSession:
    user: User
    token: str
    csrf: str


def csrf_token(secret: str, raw_token: str) -> str:
    return hmac.new(secret.encode(), f"admin-csrf:{raw_token}".encode(), hashlib.sha256).hexdigest()


def _secret(request: Request) -> str:
    return str(request.app.state.settings.token_secret.get_secret_value())


async def admin_session(request: Request) -> AdminSession:
    """The signed-in admin, from the cookie only (a header token is not a session)."""
    raw = request.cookies.get(COOKIE)
    if not raw:
        raise NotSignedInError
    services: Services = request.app.state.services
    try:
        user = await services.authenticate.execute(raw, scope="admin")
    except UnauthorizedError:
        raise NotSignedInError from None
    if user.role != UserRole.ADMIN or user.disabled:
        raise NotAdminError
    return AdminSession(user, raw, csrf_token(_secret(request), raw))


def check_csrf(session: AdminSession, posted: str | None) -> None:
    if not posted or not hmac.compare_digest(posted.encode(), session.csrf.encode()):
        raise BadCsrfError
