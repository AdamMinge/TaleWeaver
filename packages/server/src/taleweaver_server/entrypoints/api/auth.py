"""Accounts: log in and out, redeem an invite, who am I, create invites (admins)."""

from fastapi import APIRouter, Request, Response, status
from taleweaver_protocol import (
    InviteRequest,
    InviteResponse,
    LoginRequest,
    RedeemInviteRequest,
    TokenResponse,
    UserInfo,
)

from taleweaver_server.application.views import user_info
from taleweaver_server.domain.models import UserRole

from .deps import SESSION_COOKIE, ServicesDep, TokenDep, UserDep, client_address

router = APIRouter()

SESSION_MAX_AGE = 30 * 24 * 3600  # the server's idle rule still logs an unused token out
SESSION_PATH = "/api/v1"


def _set_session(request: Request, response: Response, token: str) -> None:
    """The browser's login: a cookie no page script can read, sent only from this site."""
    secure = request.url.scheme == "https" or request.app.state.settings.environment == "prod"
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_MAX_AGE,
        path=SESSION_PATH,
        secure=secure,
        httponly=True,
        samesite="strict",
    )


@router.post("/auth/login")
async def login(body: LoginRequest, request: Request, services: ServicesDep) -> TokenResponse:
    user, token = await services.login.execute(
        body.username, body.password, client=client_address(request)
    )
    return TokenResponse(token=token, user=user_info(user, pictures=services.pictures.on))


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(services: ServicesDep, token: TokenDep) -> Response:
    await services.logout.execute(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/redeem-invite", status_code=status.HTTP_201_CREATED)
async def redeem_invite(body: RedeemInviteRequest, services: ServicesDep) -> TokenResponse:
    user, token = await services.redeem_invite.execute(body.code, body.username, body.password)
    return TokenResponse(token=token, user=user_info(user, pictures=services.pictures.on))


@router.post("/auth/session")
async def session_login(
    body: LoginRequest, request: Request, response: Response, services: ServicesDep
) -> UserInfo:
    """Log in from a browser: the token goes into the session cookie, never the page."""
    user, token = await services.login.execute(
        body.username, body.password, client=client_address(request)
    )
    _set_session(request, response, token)
    return user_info(user, pictures=services.pictures.on)


@router.post("/auth/session/redeem", status_code=status.HTTP_201_CREATED)
async def session_redeem(
    body: RedeemInviteRequest, request: Request, response: Response, services: ServicesDep
) -> UserInfo:
    user, token = await services.redeem_invite.execute(body.code, body.username, body.password)
    _set_session(request, response, token)
    return user_info(user, pictures=services.pictures.on)


@router.delete("/auth/session", status_code=status.HTTP_204_NO_CONTENT)
async def session_logout(request: Request, services: ServicesDep) -> Response:
    """Log the browser out: the token is deleted and the cookie cleared (no session: fine)."""
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await services.logout.execute(token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(SESSION_COOKIE, path=SESSION_PATH, httponly=True, samesite="strict")
    return response


@router.get("/me")
async def me(user: UserDep, services: ServicesDep) -> UserInfo:
    return user_info(user, pictures=services.pictures.on)


@router.post("/invites", status_code=status.HTTP_201_CREATED)
async def create_invite(
    body: InviteRequest, user: UserDep, services: ServicesDep
) -> InviteResponse:
    code, expires = await services.create_invite.execute(user.id, UserRole(body.role))
    return InviteResponse(code=code, expires_at=expires)
