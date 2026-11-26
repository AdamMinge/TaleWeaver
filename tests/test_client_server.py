"""The real client against the real server (in-memory storage), in one process."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import pytest
import uvicorn
from api_helpers import PASSWORD, MemoryApp, memory_app
from fastapi import FastAPI
from taleweaver_client.api import ApiClient
from taleweaver_client.connection import ConnectionLostError, OpenRefusedError, PlayConnection
from taleweaver_protocol import Command, NewGameRequest, Panel
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import UserRole


async def test_api_client_against_the_real_server() -> None:
    m = memory_app()
    await m.add_user("root", role=UserRole.ADMIN)
    await m.publish_base_pack()
    transport = httpx.ASGITransport(app=m.app)
    async with ApiClient("http://test", transport=transport) as anonymous:
        admin = anonymous.with_token((await anonymous.login("root", PASSWORD)).token)
        invite = await admin.create_invite()
        joined = await anonymous.redeem_invite(invite.code, "mira", "a long password")
        player = anonymous.with_token(joined.token)
        assert (await player.me()).username == "mira"
        assert [p.pack_id for p in await player.packs()] == ["base"]
        archetype = (await player.archetypes("base"))[0]
        game_id = await player.create_game(
            NewGameRequest(
                pack_id="base", archetype_id=archetype.id, hero_name="Mira", title="Drowned Road"
            )
        )
        assert [g.id for g in await player.games()] == [game_id]
        await player.archive_game(game_id)
        assert await player.games() == []
        await player.logout()


@asynccontextmanager
async def serving(app: FastAPI) -> AsyncIterator[str]:
    """The app on a free local port, in this event loop."""
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


async def game_and_token(m: MemoryApp) -> tuple[UUID, str]:
    owner = await m.add_user()
    await m.publish_base_pack()
    game_id = await m.services.create_game.execute(
        NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
        )
    )
    _, token = await m.services.login.execute("mira", PASSWORD)
    return game_id, token


async def test_connection_handshake_and_commands() -> None:
    m = memory_app()
    game_id, token = await game_and_token(m)
    async with serving(m.app) as base:
        conn, welcome = await PlayConnection.open(base, token, game_id)
        assert welcome.game.hero_name == "Mira"
        await conn.send(Command(name="party"))
        first = await anext(aiter(conn.messages()))
        assert isinstance(first, Panel)
        await conn.close()


async def test_taken_over_connection_ends_with_4001_reason() -> None:
    m = memory_app()
    game_id, token = await game_and_token(m)
    async with serving(m.app) as base:
        first, _ = await PlayConnection.open(base, token, game_id)
        second, _ = await PlayConnection.open(base, token, game_id)
        with pytest.raises(ConnectionLostError) as e:
            async for _ in first.messages():
                pass
        assert (e.value.reason.code, e.value.reason.retry) == (4001, False)
        await second.close()


async def test_bad_token_is_refused_with_4003_reason() -> None:
    m = memory_app()
    game_id, _ = await game_and_token(m)
    async with serving(m.app) as base:
        with pytest.raises(OpenRefusedError) as e:
            await PlayConnection.open(base, "not-a-token", game_id)
    assert (e.value.reason.code, e.value.reason.retry) == (4003, False)


async def test_unreachable_server_is_refused_and_retryable() -> None:
    with pytest.raises(OpenRefusedError) as e:
        await PlayConnection.open("http://127.0.0.1:1", "t", UUID(int=1))
    assert e.value.reason.retry
