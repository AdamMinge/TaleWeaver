"""Accounts: log in and out, redeem an invite, who am I, create invites (admins)."""

from fastapi import APIRouter, Response, status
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

from .deps import ServicesDep, TokenDep, UserDep

router = APIRouter()


@router.post("/auth/login")
async def login(body: LoginRequest, services: ServicesDep) -> TokenResponse:
    user, token = await services.login.execute(body.username, body.password)
    return TokenResponse(token=token, user=user_info(user))


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(services: ServicesDep, token: TokenDep) -> Response:
    await services.logout.execute(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/redeem-invite", status_code=status.HTTP_201_CREATED)
async def redeem_invite(body: RedeemInviteRequest, services: ServicesDep) -> TokenResponse:
    user, token = await services.redeem_invite.execute(body.code, body.username, body.password)
    return TokenResponse(token=token, user=user_info(user))


@router.get("/me")
async def me(user: UserDep) -> UserInfo:
    return user_info(user)


@router.post("/invites", status_code=status.HTTP_201_CREATED)
async def create_invite(
    body: InviteRequest, user: UserDep, services: ServicesDep
) -> InviteResponse:
    code, expires = await services.create_invite.execute(user.id, UserRole(body.role))
    return InviteResponse(code=code, expires_at=expires)
