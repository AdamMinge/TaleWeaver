"""Accounts: invite-only sign-up, password login with a throttle, and opaque tokens.

Tokens and invite codes are random strings handed out once; only their HMAC (keyed by
the server's token secret) is stored, so a copy of the database can't log anyone in.
"""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from taleweaver_server.domain.errors import (
    DomainError,
    ForbiddenError,
    TooManyAttemptsError,
    UnauthorizedError,
)
from taleweaver_server.domain.models import AuditEntry, AuthToken, Invite, User, UserRole
from taleweaver_server.domain.ports import Clock, PasswordHasher, UnitOfWork, UnitOfWorkFactory

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
PASSWORD_MIN, PASSWORD_MAX = 10, 200
TOKEN_IDLE = timedelta(days=180)
INVITE_LIFETIME = timedelta(days=7)
TOKEN_BYTES, INVITE_BYTES = 32, 16
WRONG_LOGIN = "wrong username or password"
NOT_LOGGED_IN = "not logged in"
BAD_INVITE = "invalid or expired invite"


class TokenCodec:
    """Makes random tokens/codes and their HMAC-SHA256 digests (what gets stored)."""

    def __init__(self, secret: bytes) -> None:
        self._secret = secret

    def digest(self, raw: str) -> str:
        return hmac.new(self._secret, raw.encode(), hashlib.sha256).hexdigest()

    def new(self, nbytes: int = TOKEN_BYTES) -> tuple[str, str]:
        raw = secrets.token_urlsafe(nbytes)
        return raw, self.digest(raw)


class LoginThrottle:
    """At most `max_failures` login attempts per username within `window` (in memory).

    `attempt` reserves a slot before the password is checked, with no `await` in between,
    so a burst of concurrent guesses can't all slip past; `succeeded` gives it back.
    """

    SWEEP_EVERY = 1000  # attempts between sweeps of names whose failures have all expired

    def __init__(
        self, clock: Clock, max_failures: int = 5, window: timedelta = timedelta(minutes=15)
    ) -> None:
        self._clock = clock
        self._max = max_failures
        self._window = window
        self._failures: dict[str, list[datetime]] = {}
        self._since_sweep = 0

    def attempt(self, key: str) -> None:
        now = self._clock()
        recent = [t for t in self._failures.get(key, []) if t > now - self._window]
        if len(recent) >= self._max:
            raise TooManyAttemptsError("too many failed logins; try again later")
        self._failures[key] = [*recent, now]
        self._maybe_sweep(now)

    def succeeded(self, key: str) -> None:
        self._failures.pop(key, None)

    def tracked(self) -> int:
        return len(self._failures)

    def _maybe_sweep(self, now: datetime) -> None:
        self._since_sweep += 1
        if self._since_sweep < self.SWEEP_EVERY:
            return
        self._since_sweep = 0
        cutoff = now - self._window
        for key in [k for k, ts in self._failures.items() if not ts or ts[-1] <= cutoff]:
            del self._failures[key]


def check_credentials_shape(username: str, password: str) -> None:
    if not USERNAME_RE.fullmatch(username):
        raise DomainError("username must be 3-32 letters, digits, '_', '.' or '-'")
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise DomainError(f"password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters")


async def issue_token(uow: UnitOfWork, codec: TokenCodec, user: User, now: datetime) -> str:
    raw, digest = codec.new()
    await uow.tokens.add(
        AuthToken(id=uuid4(), user_id=user.id, token_hash=digest, created_at=now, last_used_at=now)
    )
    return raw


INVALID_NAME_KEY = "\x00invalid"  # one throttle bucket for names that can't exist


class Login:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        hasher: PasswordHasher,
        codec: TokenCodec,
        throttle: LoginThrottle,
        clock: Clock,
    ) -> None:
        self._uow_factory, self._hasher, self._codec = uow_factory, hasher, codec
        self._throttle, self._clock = throttle, clock
        self._dummy_hash: str | None = None

    async def _dummy(self) -> str:
        """Verified for unknown users too, so a wrong name takes as long as a wrong password."""
        if self._dummy_hash is None:
            self._dummy_hash = await self._hasher.hash(secrets.token_urlsafe(16))
        return self._dummy_hash

    async def execute(self, username: str, password: str) -> tuple[User, str]:
        valid_name = USERNAME_RE.fullmatch(username) is not None
        # Only names that can exist reach the database; they are ASCII, so Python and
        # Postgres agree on lower-case and every spelling shares one throttle bucket.
        key = username.lower() if valid_name else INVALID_NAME_KEY
        self._throttle.attempt(key)  # reserved before any await
        if not valid_name:
            await self._hasher.verify(await self._dummy(), password)
            raise UnauthorizedError(WRONG_LOGIN)
        async with self._uow_factory() as uow:
            user = await uow.users.by_username(username)
            stored = user.password_hash if user and user.password_hash else await self._dummy()
            matches = await self._hasher.verify(stored, password)
            if user is None or user.disabled or user.password_hash is None or not matches:
                raise UnauthorizedError(WRONG_LOGIN)
            self._throttle.succeeded(key)
            token = await issue_token(uow, self._codec, user, self._clock())
            await uow.commit()
        return user, token


class Logout:
    def __init__(self, uow_factory: UnitOfWorkFactory, codec: TokenCodec) -> None:
        self._uow_factory, self._codec = uow_factory, codec

    async def execute(self, raw_token: str) -> None:
        async with self._uow_factory() as uow:
            token = await uow.tokens.by_hash(self._codec.digest(raw_token))
            if token is not None:
                await uow.tokens.delete(token.id)
                await uow.commit()


class Authenticate:
    def __init__(self, uow_factory: UnitOfWorkFactory, codec: TokenCodec, clock: Clock) -> None:
        self._uow_factory, self._codec, self._clock = uow_factory, codec, clock

    async def execute(self, raw_token: str) -> User:
        now = self._clock()
        async with self._uow_factory() as uow:
            token = await uow.tokens.by_hash(self._codec.digest(raw_token))
            if token is None or now - token.last_used_at > TOKEN_IDLE:
                raise UnauthorizedError(NOT_LOGGED_IN)
            user = await uow.users.get(token.user_id)
            if user is None or user.disabled:
                raise UnauthorizedError(NOT_LOGGED_IN)
            await uow.tokens.touch(token.id, now)
            await uow.commit()
        return user


class CreateInvite:
    def __init__(self, uow_factory: UnitOfWorkFactory, codec: TokenCodec, clock: Clock) -> None:
        self._uow_factory, self._codec, self._clock = uow_factory, codec, clock

    async def execute(self, admin_id: UUID, role: UserRole) -> tuple[str, datetime]:
        now = self._clock()
        async with self._uow_factory() as uow:
            admin = await uow.users.get(admin_id)
            if admin is None or admin.role != UserRole.ADMIN:
                raise ForbiddenError("only admins can create invites")
            raw, digest = self._codec.new(INVITE_BYTES)
            expires = now + INVITE_LIFETIME
            await uow.invites.add(
                Invite(
                    id=uuid4(),
                    code_hash=digest,
                    role=role,
                    created_by=admin.id,
                    created_at=now,
                    expires_at=expires,
                )
            )
            await uow.audit.add(  # the code itself is never logged
                AuditEntry(
                    id=uuid4(), at=now, admin_id=admin.id, action="invite", target=role.value
                )
            )
            await uow.commit()
        return raw, expires


class RedeemInvite:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        hasher: PasswordHasher,
        codec: TokenCodec,
        clock: Clock,
    ) -> None:
        self._uow_factory, self._hasher = uow_factory, hasher
        self._codec, self._clock = codec, clock

    async def execute(self, code: str, username: str, password: str) -> tuple[User, str]:
        check_credentials_shape(username, password)
        now = self._clock()
        async with self._uow_factory() as uow:
            invite = await uow.invites.by_hash(self._codec.digest(code))
            if invite is None or invite.used_by is not None or invite.expires_at <= now:
                raise UnauthorizedError(BAD_INVITE)
            user = User(
                id=uuid4(),
                username=username,
                role=invite.role,
                password_hash=await self._hasher.hash(password),
                created_at=now,
            )
            await uow.users.add(user)  # DomainError when taken: nothing is committed
            await uow.invites.mark_used(invite.id, user.id, now)
            token = await issue_token(uow, self._codec, user, now)
            await uow.commit()
        return user, token


class BootstrapAdmin:
    def __init__(
        self, uow_factory: UnitOfWorkFactory, hasher: PasswordHasher, clock: Clock
    ) -> None:
        self._uow_factory, self._hasher, self._clock = uow_factory, hasher, clock

    async def execute(self, username: str, password: str) -> bool:
        """Create the admin unless a user with that name exists (never changes one)."""
        check_credentials_shape(username, password)
        async with self._uow_factory() as uow:
            if await uow.users.by_username(username) is not None:
                return False
            await uow.users.add(
                User(
                    id=uuid4(),
                    username=username,
                    role=UserRole.ADMIN,
                    password_hash=await self._hasher.hash(password),
                    created_at=self._clock(),
                )
            )
            await uow.commit()
        return True
