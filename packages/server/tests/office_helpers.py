"""An admin's office for the admin use-case tests: a memory store, a clock and root."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import uuid4

from builders import FakeClock, fixed_live, user
from fakes import MemoryStore, PlainHasher, memory_uow_factory
from taleweaver_server.application.accounts import Login, LoginThrottle, TokenCodec
from taleweaver_server.application.admin import AuditLog
from taleweaver_server.domain.llm import LLMUsage
from taleweaver_server.domain.models import UsageRecord, User, UserRole

LIVE = fixed_live()
PASSWORD = "correct horse battery"


@dataclass
class Office:
    store: MemoryStore
    clock: FakeClock
    admin: User
    codec: TokenCodec

    @property
    def factory(self) -> Any:
        return memory_uow_factory(self.store)

    async def add(self, u: User) -> User:
        async with self.factory() as uow:
            await uow.users.add(u)
            await uow.commit()
        return u

    async def login(self, username: str, password: str = PASSWORD) -> str:
        login = Login(
            self.factory, PlainHasher(), self.codec, LoginThrottle(self.clock), self.clock
        )
        _, token = await login.execute(username, password)
        return token

    async def audit(self) -> list[Any]:
        return (await AuditLog(self.factory).execute(self.admin)).entries


async def office() -> Office:
    store, clock = MemoryStore(), FakeClock()
    o = Office(
        store,
        clock,
        user("root", role=UserRole.ADMIN, password_hash=f"plain:{PASSWORD}"),
        TokenCodec(b"s" * 40),
    )
    await o.add(o.admin)
    return o


def spend(who: User, cost: str, at: Any) -> UsageRecord:
    return UsageRecord(
        id=uuid4(),
        user_id=who.id,
        game_id=None,
        role="decide",
        provider="x",
        model="m",
        usage=LLMUsage(input_tokens=1, output_tokens=1),
        cost_usd=Decimal(cost),
        created_at=at,
    )
