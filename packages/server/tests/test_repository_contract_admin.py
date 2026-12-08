"""The admin's queries, on the in-memory fakes and Postgres alike."""

from uuid import uuid4

from builders import at, user
from taleweaver_server.domain.models import AuthToken
from taleweaver_server.domain.ports import UnitOfWorkFactory


async def test_a_token_keeps_its_scope(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    token = AuthToken(
        id=uuid4(),
        user_id=u.id,
        token_hash="h",
        created_at=at(0),
        last_used_at=at(0),
        scope="admin",
    )
    async with uow_factory() as uow:
        await uow.users.add(u)
        await uow.tokens.add(token)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.tokens.by_hash("h") == token
