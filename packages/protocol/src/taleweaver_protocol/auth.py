"""Accounts: logging in, invites and who you are."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import StringConstraints

from ._base import WireModel

Role = Literal["player", "admin"]

# Generous upper bounds: the server checks the real rules; these only stop huge inputs.
Username = Annotated[str, StringConstraints(max_length=64)]
Password = Annotated[str, StringConstraints(max_length=200)]
Code = Annotated[str, StringConstraints(max_length=64)]


class LoginRequest(WireModel):
    username: Username
    password: Password


class RedeemInviteRequest(WireModel):
    code: Code
    username: Username
    password: Password


class UserInfo(WireModel):
    id: UUID
    username: str
    role: Role
    pictures: bool = False  # since 1.11: the server makes pictures (ask for them)


class TokenResponse(WireModel):
    token: str
    user: UserInfo


class InviteRequest(WireModel):
    role: Role = "player"


class InviteResponse(WireModel):
    code: str
    expires_at: datetime
