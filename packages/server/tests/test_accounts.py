import asyncio

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, PlainHasher, memory_uow_factory
from taleweaver_server.adapters.security import Argon2Hasher
from taleweaver_server.application.accounts import (
    Authenticate,
    BootstrapAdmin,
    CreateInvite,
    Login,
    LoginThrottle,
    Logout,
    RedeemInvite,
    TokenCodec,
)
from taleweaver_server.domain.errors import (
    DomainError,
    ForbiddenError,
    TooManyAttemptsError,
    UnauthorizedError,
)
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import UnitOfWorkFactory

PASSWORD = "correct horse"
CODEC = TokenCodec(b"k" * 32)


class Accounts:
    def __init__(self) -> None:
        self.store = MemoryStore()
        self.factory: UnitOfWorkFactory = memory_uow_factory(self.store)
        self.clock = FakeClock()
        hasher = PlainHasher()
        self.login = Login(self.factory, hasher, CODEC, LoginThrottle(self.clock), self.clock)
        self.logout = Logout(self.factory, CODEC)
        self.authenticate = Authenticate(self.factory, CODEC, self.clock)
        self.create_invite = CreateInvite(self.factory, CODEC, self.clock)
        self.redeem = RedeemInvite(self.factory, hasher, CODEC, self.clock)
        self.bootstrap = BootstrapAdmin(self.factory, hasher, self.clock)

    async def add_user(self, username: str = "mira", **update: object) -> User:
        u = user(username, password_hash=f"plain:{PASSWORD}", **update)
        async with self.factory() as uow:
            await uow.users.add(u)
            await uow.commit()
        return u


async def test_login_success_issues_a_working_token() -> None:
    a = Accounts()
    mira = await a.add_user()
    who, token = await a.login.execute("MIRA", PASSWORD)
    assert who == mira
    assert await a.authenticate.execute(token) == mira


async def test_wrong_password_unknown_user_and_disabled_look_identical() -> None:
    a = Accounts()
    await a.add_user()
    await a.add_user("ghost", disabled=True)
    messages = set()
    for name, password in (("mira", "wrong password"), ("nobody", PASSWORD), ("ghost", PASSWORD)):
        with pytest.raises(UnauthorizedError) as e:
            await a.login.execute(name, password)
        messages.add(str(e.value))
    assert messages == {"wrong username or password"}


async def test_throttle_blocks_after_five_failures_until_the_window_passes() -> None:
    a = Accounts()
    await a.add_user()
    for _ in range(5):
        with pytest.raises(UnauthorizedError):
            await a.login.execute("mira", "wrong password")
    with pytest.raises(TooManyAttemptsError):
        await a.login.execute("Mira", PASSWORD)
    a.clock.advance(minutes=16)
    assert (await a.login.execute("mira", PASSWORD))[0].username == "mira"


async def test_only_token_hashes_are_stored() -> None:
    a = Accounts()
    await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD)
    (stored,) = a.store.data.tokens.values()
    assert stored.token_hash == CODEC.digest(token)
    assert token not in stored.model_dump_json()
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(stored.token_hash)


async def test_logout_revokes_the_token() -> None:
    a = Accounts()
    await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD)
    await a.logout.execute(token)
    await a.logout.execute(token)  # twice is fine
    with pytest.raises(UnauthorizedError, match="not logged in"):
        await a.authenticate.execute(token)


async def test_tokens_expire_after_180_idle_days_and_use_keeps_them_alive() -> None:
    a = Accounts()
    await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD)
    a.clock.advance(days=179)
    await a.authenticate.execute(token)
    a.clock.advance(days=179)
    await a.authenticate.execute(token)
    a.clock.advance(days=181)
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(token)


async def test_disabled_users_tokens_stop_working() -> None:
    a = Accounts()
    mira = await a.add_user()
    _, token = await a.login.execute("mira", PASSWORD)
    a.store.data.users[mira.id] = mira.model_copy(update={"disabled": True})
    with pytest.raises(UnauthorizedError):
        await a.authenticate.execute(token)


async def test_invite_flow_creates_user_with_role_and_is_single_use() -> None:
    a = Accounts()
    root = await a.add_user("root", role=UserRole.ADMIN)
    code, expires = await a.create_invite.execute(root.id, UserRole.PLAYER)
    assert (expires - a.clock.now).days == 7
    newbie, token = await a.redeem.execute(code, "newbie", "a long password")
    assert newbie.role == UserRole.PLAYER
    assert await a.authenticate.execute(token) == newbie
    assert code not in a.store.data.invites[next(iter(a.store.data.invites))].model_dump_json()
    with pytest.raises(UnauthorizedError, match="invalid or expired invite"):
        await a.redeem.execute(code, "second", "a long password")


async def test_expired_or_unknown_invite() -> None:
    a = Accounts()
    root = await a.add_user("root", role=UserRole.ADMIN)
    code, _ = await a.create_invite.execute(root.id, UserRole.PLAYER)
    a.clock.advance(days=7, seconds=1)
    for c in (code, "made-up"):
        with pytest.raises(UnauthorizedError, match="invalid or expired invite"):
            await a.redeem.execute(c, "newbie", "a long password")


@pytest.mark.parametrize(
    ("username", "password", "match"),
    [
        ("ab", "a long password", "username"),
        ("bad name", "a long password", "username"),
        ("newbie", "short", "password"),
        ("newbie", "x" * 201, "password"),
    ],
)
async def test_redeem_validates_username_and_password(
    username: str, password: str, match: str
) -> None:
    a = Accounts()
    root = await a.add_user("root", role=UserRole.ADMIN)
    code, _ = await a.create_invite.execute(root.id, UserRole.PLAYER)
    with pytest.raises(DomainError, match=match):
        await a.redeem.execute(code, username, password)


async def test_redeem_rejects_a_taken_username_and_keeps_the_invite_unused() -> None:
    a = Accounts()
    root = await a.add_user("root", role=UserRole.ADMIN)
    code, _ = await a.create_invite.execute(root.id, UserRole.PLAYER)
    with pytest.raises(DomainError, match="username already taken"):
        await a.redeem.execute(code, "ROOT", "a long password")
    newbie, _ = await a.redeem.execute(code, "newbie", "a long password")
    assert newbie.username == "newbie"


async def test_only_admins_create_invites() -> None:
    a = Accounts()
    mira = await a.add_user()
    with pytest.raises(ForbiddenError):
        await a.create_invite.execute(mira.id, UserRole.PLAYER)


async def test_bootstrap_admin_is_idempotent() -> None:
    a = Accounts()
    assert await a.bootstrap.execute("root", PASSWORD) is True
    assert await a.bootstrap.execute("root", "another password") is False
    who, _ = await a.login.execute("root", PASSWORD)
    assert who.role == UserRole.ADMIN


async def test_argon2_hasher_round_trip() -> None:
    hasher = Argon2Hasher()
    stored = await hasher.hash(PASSWORD)
    assert stored.startswith("$argon2")
    assert await hasher.verify(stored, PASSWORD)
    assert not await hasher.verify(stored, "wrong")
    assert not await hasher.verify("not a hash", PASSWORD)


async def test_a_burst_of_concurrent_guesses_gets_only_five_tries() -> None:
    a = Accounts()
    await a.add_user()
    guesses = [a.login.execute("mira", f"wrong guess {i:03}") for i in range(30)]
    results = await asyncio.gather(
        *guesses, a.login.execute("mira", PASSWORD), return_exceptions=True
    )
    wrong = [r for r in results if isinstance(r, UnauthorizedError)]
    blocked = [r for r in results if isinstance(r, TooManyAttemptsError)]
    assert len(wrong) == 5
    assert len(blocked) == 26  # including the right password, sent last


async def test_usernames_outside_the_rules_never_reach_an_account(
    uow_factory: UnitOfWorkFactory,
) -> None:
    hasher = PlainHasher()
    clock = FakeClock()
    async with uow_factory() as uow:
        await uow.users.add(user("alice", password_hash=f"plain:{PASSWORD}"))
        await uow.commit()
    login = Login(uow_factory, hasher, CODEC, LoginThrottle(clock), clock)
    for lookalike in ("al\u0130ce", " alice", "alice\n", "x" * 5000):
        with pytest.raises(UnauthorizedError, match="wrong username or password"):
            await login.execute(lookalike, PASSWORD)
    assert (await login.execute("ALICE", PASSWORD))[0].username == "alice"


def test_the_throttle_keeps_no_entry_for_names_that_never_failed() -> None:
    throttle = LoginThrottle(FakeClock())
    for i in range(100):
        throttle.attempt(f"user{i}")
        throttle.succeeded(f"user{i}")
    assert throttle.tracked() == 0
