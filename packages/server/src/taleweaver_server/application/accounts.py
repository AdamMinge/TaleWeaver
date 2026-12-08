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
from taleweaver_server.domain.models import (
    AuditEntry,
    AuthToken,
    Invite,
    TokenScope,
    User,
    UserRole,
)
from taleweaver_server.domain.ports import Clock, PasswordHasher, UnitOfWork, UnitOfWorkFactory

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
PASSWORD_MIN, PASSWORD_MAX = 10, 200
TOKEN_IDLE = timedelta(days=180)
ADMIN_IDLE = timedelta(hours=12)  # an admin-panel sign-in: short, whatever is going on
ADMIN_LIFETIME = timedelta(days=7)
TOUCH_EVERY = timedelta(minutes=1)  # a token's last use is written at most this often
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
    """Failed logins, counted in memory over `window`: at most `max_failures` for one name
    from one client address, and `max_per_client` for one address across every name. One
    address can't guess at many accounts, and nobody can lock anyone else out.

    `attempt` reserves a slot in both counts before the password is checked, with no
    `await` in between, so a burst of concurrent guesses can't all slip past; `succeeded`
    gives both back.
    """

    SWEEP_EVERY = 1000  # attempts between sweeps of keys whose failures have all expired

    def __init__(
        self,
        clock: Clock,
        max_failures: int = 5,
        window: timedelta = timedelta(minutes=15),
        max_per_client: int = 20,
    ) -> None:
        self._clock = clock
        self._max, self._max_client = max_failures, max_per_client
        self._window = window
        self._failures: dict[str, list[datetime]] = {}
        self._since_sweep = 0

    @staticmethod
    def _keys(name: str, client: str) -> tuple[str, str]:
        return f"{client}\x00{name}", f"{client}\x00"

    def _recent(self, key: str, now: datetime) -> list[datetime]:
        return [t for t in self._failures.get(key, []) if t > now - self._window]

    def attempt(self, name: str, client: str = "") -> None:
        now = self._clock()
        name_key, client_key = self._keys(name, client)
        by_name, by_client = self._recent(name_key, now), self._recent(client_key, now)
        if len(by_name) >= self._max or len(by_client) >= self._max_client:
            raise TooManyAttemptsError("too many failed logins; try again later")
        self._failures[name_key] = [*by_name, now]
        self._failures[client_key] = [*by_client, now]
        self._maybe_sweep(now)

    def succeeded(self, name: str, client: str = "") -> None:
        name_key, client_key = self._keys(name, client)
        self._failures.pop(name_key, None)
        if by_client := self._failures.get(client_key):
            by_client.pop()  # the slot this attempt reserved
            if not by_client:
                del self._failures[client_key]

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


async def issue_token(
    uow: UnitOfWork, codec: TokenCodec, user: User, now: datetime, scope: TokenScope = "play"
) -> str:
    raw, digest = codec.new()
    await uow.tokens.add(
        AuthToken(
            id=uuid4(),
            user_id=user.id,
            token_hash=digest,
            created_at=now,
            last_used_at=now,
            scope=scope,
        )
    )
    return raw


def expired(token: AuthToken, now: datetime) -> bool:
    if token.scope == "admin":
        return now - token.last_used_at > ADMIN_IDLE or now - token.created_at > ADMIN_LIFETIME
    return now - token.last_used_at > TOKEN_IDLE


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

    async def execute(
        self, username: str, password: str, *, client: str = "", scope: TokenScope = "play"
    ) -> tuple[User, str]:
        """`client` is the caller's address (for the throttle); `scope` what the token opens."""
        valid_name = USERNAME_RE.fullmatch(username) is not None
        # Only names that can exist reach the database; they are ASCII, so Python and
        # Postgres agree on lower-case and every spelling shares one throttle bucket.
        key = username.lower() if valid_name else INVALID_NAME_KEY
        self._throttle.attempt(key, client)  # reserved before any await
        if not valid_name:
            await self._hasher.verify(await self._dummy(), password)
            raise UnauthorizedError(WRONG_LOGIN)
        async with self._uow_factory() as uow:
            user = await uow.users.by_username(username)
            stored = user.password_hash if user and user.password_hash else await self._dummy()
            matches = await self._hasher.verify(stored, password)
            if user is None or user.disabled or user.password_hash is None or not matches:
                raise UnauthorizedError(WRONG_LOGIN)
            self._throttle.succeeded(key, client)
            token = await issue_token(uow, self._codec, user, self._clock(), scope)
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

    async def execute(self, raw_token: str, scope: TokenScope = "play") -> User:
        now = self._clock()
        async with self._uow_factory() as uow:
            token = await uow.tokens.by_hash(self._codec.digest(raw_token))
            if token is None or token.scope != scope or expired(token, now):
                raise UnauthorizedError(NOT_LOGGED_IN)
            user = await uow.users.get(token.user_id)
            if user is None or user.disabled:
                raise UnauthorizedError(NOT_LOGGED_IN)
            if now - token.last_used_at >= TOUCH_EVERY:  # not a write for every request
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
