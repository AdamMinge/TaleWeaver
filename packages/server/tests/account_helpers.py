"""The accounts use cases over a memory store, for the sign-in tests."""

from builders import FakeClock, user
from fakes import MemoryStore, PlainHasher, memory_uow_factory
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
from taleweaver_server.domain.models import User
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
