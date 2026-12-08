"""Request dependencies: the services and the logged-in user.

A token comes as `Authorization: Bearer …` (tools, tests) or, from a browser, in the
HttpOnly cookie `tw_session`. A cookie-authenticated request must also carry
`X-TaleWeaver: web`, which no cross-site form can send and no cross-site script can send
without a CORS preflight this server never grants.
"""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request
from starlette.requests import HTTPConnection

from taleweaver_server.domain.errors import UnauthorizedError
from taleweaver_server.domain.models import User
from taleweaver_server.entrypoints.wiring import Services

BEARER = "bearer "
SESSION_COOKIE = "tw_session"
WEB_HEADER = ("x-taleweaver", "web")
NOT_LOGGED_IN = "not logged in"


def client_address(request: Request) -> str:
    """Who is asking, for the login throttle (the proxy's view when behind one)."""
    return request.client.host if request.client else ""


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def _bearer(connection: HTTPConnection) -> str | None:
    header = connection.headers.get("authorization")
    if header is None:
        return None
    if not header.lower().startswith(BEARER):
        raise UnauthorizedError(NOT_LOGGED_IN)
    return header[len(BEARER) :].strip()


def request_token(request: Request) -> str:
    """The caller's token: the bearer header, else the cookie with the web header."""
    bearer = _bearer(request)
    if bearer is not None:
        return bearer
    cookie = request.cookies.get(SESSION_COOKIE)
    name, value = WEB_HEADER
    if not cookie or request.headers.get(name) != value:
        raise UnauthorizedError(NOT_LOGGED_IN)
    return cookie


def _same_origin(connection: HTTPConnection) -> bool:
    origin, host = connection.headers.get("origin"), connection.headers.get("host")
    if not origin or not host:
        return False
    return urlsplit(origin).netloc.lower() == host.lower()


def ws_token(connection: HTTPConnection) -> str:
    """A play socket's token: the bearer header, else the cookie from a page this server
    served (the Origin must name this host: no cross-site WebSocket hijacking)."""
    bearer = _bearer(connection)
    if bearer is not None:
        return bearer
    cookie = connection.cookies.get(SESSION_COOKIE)
    if not cookie or not _same_origin(connection):
        raise UnauthorizedError(NOT_LOGGED_IN)
    return cookie


ServicesDep = Annotated[Services, Depends(get_services)]
TokenDep = Annotated[str, Depends(request_token)]


async def current_user(services: ServicesDep, token: TokenDep) -> User:
    return await services.authenticate.execute(token)


UserDep = Annotated[User, Depends(current_user)]
