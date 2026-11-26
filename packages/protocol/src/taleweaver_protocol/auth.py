"""Accounts: logging in, invites and who you are."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from ._base import WireModel

Role = Literal["player", "admin"]


class LoginRequest(WireModel):
    username: str
    password: str


class RedeemInviteRequest(WireModel):
    code: str
    username: str
    password: str


class UserInfo(WireModel):
    id: UUID
    username: str
    role: Role


class TokenResponse(WireModel):
    token: str
    user: UserInfo


class InviteRequest(WireModel):
    role: Role = "player"


class InviteResponse(WireModel):
    code: str
    expires_at: datetime
