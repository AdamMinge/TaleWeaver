"""The real FastAPI app over in-memory storage, for API tests."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from builders import FakeClock, user
from fakes import MemoryStore, PlainHasher, memory_uow_factory
from fastapi import FastAPI
from pack_builders import BASE_ENTRIES, pack_files
from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.config import load_settings
from taleweaver_server.domain.llm import LLMClient
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import ImageGenerator
from taleweaver_server.entrypoints.api.app import create_app
from taleweaver_server.entrypoints.wiring import Services, build_services

PASSWORD = "correct horse"
UNREACHABLE_DB = "postgresql+asyncpg://u:p@127.0.0.1:1/none"


@dataclass
class MemoryApp:
    app: FastAPI
    services: Services
    store: MemoryStore
    clock: FakeClock

    async def add_user(self, username: str = "mira", role: UserRole = UserRole.PLAYER) -> User:
        u = user(username, role=role, password_hash=f"plain:{PASSWORD}")
        async with memory_uow_factory(self.store)() as uow:
            await uow.users.add(u)
            await uow.commit()
        return u

    async def publish_base_pack(self, entries: str = BASE_ENTRIES) -> None:
        await PublishPackVersion(memory_uow_factory(self.store), self.clock).execute(
            pack_files(entries=entries)
        )


async def make_pictures(app: MemoryApp) -> None:
    """Run the picture worker until nothing is left to make."""
    from taleweaver_server.entrypoints.wiring import build_worker

    worker = build_worker(app.services, memory_uow_factory(app.store), {"picture"})
    while await worker.execute():
        pass


def memory_app(
    *,
    llm: LLMClient | None = None,
    scenarios: Any = None,
    images: ImageGenerator | None = None,
    **settings: Any,
) -> MemoryApp:
    store, clock = MemoryStore(), FakeClock()
    config = load_settings(
        database_url=UNREACHABLE_DB, token_secret="t" * 40, _env_file=None, **settings
    )
    services = build_services(
        config,
        memory_uow_factory(store),
        PlainHasher(),
        clock=clock,
        seed_source=lambda: 7,
        llm=llm,
        scenarios=scenarios,
        images=images,
    )
    return MemoryApp(
        create_app(config, create_db_engine(UNREACHABLE_DB), services), services, store, clock
    )


@asynccontextmanager
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        yield c


async def login(
    c: httpx.AsyncClient, username: str = "mira", password: str = PASSWORD
) -> dict[str, str]:
    r = await c.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
