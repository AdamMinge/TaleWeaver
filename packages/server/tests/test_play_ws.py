"""The play WebSocket, end to end over the real app (in-memory storage)."""

import asyncio
from dataclasses import dataclass
from uuid import UUID

import pytest
from api_helpers import PASSWORD, MemoryApp, memory_app
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from taleweaver_protocol import (
    CLOSE_BAD_HANDSHAKE,
    CLOSE_INCOMPATIBLE,
    CLOSE_NOT_FOUND,
    CLOSE_REPLACED,
    CLOSE_UNAUTHORIZED,
    Action,
    Command,
    ErrorMessage,
    Hello,
    Notice,
    Panel,
    ServerMessage,
    StoryBlock,
    TurnDone,
    Welcome,
    parse_server_message,
)
from taleweaver_server.application.games import NewGame


@dataclass
class Table:
    m: MemoryApp
    game_id: UUID
    token: str

    def url(self, game_id: UUID | None = None) -> str:
        return f"/api/v1/games/{game_id or self.game_id}/play"

    def headers(self, token: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token or self.token}"}


async def _setup() -> Table:
    m = memory_app()
    owner = await m.add_user()
    await m.add_user("bob")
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
    return Table(m, game_id, token)


@pytest.fixture
def table() -> Table:
    return asyncio.run(_setup())


def receive(ws) -> ServerMessage:  # type: ignore[no-untyped-def]
    return parse_server_message(ws.receive_text())


def hello(ws, version: str = "1.0") -> ServerMessage:  # type: ignore[no-untyped-def]
    ws.send_text(Hello(protocol_version=version).model_dump_json())
    return receive(ws)


def test_hello_welcome_and_panels(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        welcome = hello(ws)
        assert isinstance(welcome, Welcome)
        assert (welcome.game.title, welcome.game.hero_name, welcome.currency) == (
            "Drowned Road",
            "Mira",
            "gold",
        )
        ws.send_text(Command(name="party").model_dump_json())
        party = receive(ws)
        assert isinstance(party, Panel) and party.rows[0] == ("Mira L1", "HP 44/44 · MP 11/11")
        ws.send_text(Command(name="/inv").model_dump_json())
        bag = receive(ws)
        assert isinstance(bag, Panel) and bag.rows == [("Potion", "2"), ("Purse", "50 gold")]
        ws.send_text(Command(name="sheet").model_dump_json())
        sheet = receive(ws)
        assert isinstance(sheet, Panel) and ("Max hp", "44") in sheet.rows
        ws.send_text(Command(name="help").model_dump_json())
        assert isinstance(receive(ws), Panel)


def test_action_gets_placeholder_and_turn_done(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Action(text="I look around").model_dump_json())
        player, system, done = receive(ws), receive(ws), receive(ws)
    assert isinstance(player, StoryBlock) and (player.kind, player.text) == (
        "player",
        "I look around",
    )
    assert isinstance(system, StoryBlock) and system.kind == "system"
    assert isinstance(done, TurnDone)


def test_unknown_command_and_garbage_keep_the_connection(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="dance").model_dump_json())
        unknown = receive(ws)
        ws.send_text("{not json")
        garbage = receive(ws)
        ws.send_text(Command(name="party").model_dump_json())
        still_here = receive(ws)
    assert isinstance(unknown, ErrorMessage) and unknown.code == "unknown_command"
    assert isinstance(garbage, ErrorMessage) and garbage.code == "bad_message"
    assert isinstance(still_here, Panel)


def closes_with(ws, code: int) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(WebSocketDisconnect) as e:
        while True:
            ws.receive_text()
    assert e.value.code == code


def test_incompatible_protocol_closes_4009(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        reply = hello(ws, "2.0")
        assert isinstance(reply, ErrorMessage) and reply.code == "incompatible_protocol"
        closes_with(ws, CLOSE_INCOMPATIBLE)


def test_no_hello_closes_4000(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        ws.send_text(Action(text="hi").model_dump_json())
        closes_with(ws, CLOSE_BAD_HANDSHAKE)


def test_bad_token_closes_4003(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers("nope")) as ws,
    ):
        assert isinstance(receive(ws), ErrorMessage)
        closes_with(ws, CLOSE_UNAUTHORIZED)


def test_other_players_or_archived_game_closes_4004(table: Table) -> None:
    _, bob_token = asyncio.run(table.m.services.login.execute("bob", PASSWORD))
    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers(bob_token)) as ws:
            assert isinstance(receive(ws), ErrorMessage)
            closes_with(ws, CLOSE_NOT_FOUND)
        owner = asyncio.run(table.m.services.authenticate.execute(table.token))
        asyncio.run(table.m.services.archive_game.execute(table.game_id, owner.id))
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(receive(ws), ErrorMessage)
            closes_with(ws, CLOSE_NOT_FOUND)


def test_second_connection_takes_over(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as first,
    ):
        hello(first)
        with client.websocket_connect(table.url(), headers=table.headers()) as second:
            assert isinstance(hello(second), Welcome)
            notice = receive(first)
            assert isinstance(notice, Notice) and "somewhere else" in notice.text
            closes_with(first, CLOSE_REPLACED)
            second.send_text(Command(name="party").model_dump_json())
            assert isinstance(receive(second), Panel)


def test_binary_frames_are_bad_messages_not_crashes(table: Table) -> None:
    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            hello(ws)
            ws.send_bytes(b"\x00\x01")
            reply = receive(ws)
            assert isinstance(reply, ErrorMessage) and reply.code == "bad_message"
            ws.send_text(Command(name="party").model_dump_json())
            assert isinstance(receive(ws), Panel)
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            ws.send_bytes(b"\x00")
            closes_with(ws, CLOSE_BAD_HANDSHAKE)


def test_newer_minor_hello_with_new_fields_is_welcome(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        ws.send_text(
            '{"type": "hello", "protocol_version": "1.4", "after_seq": 0, "client": "taleweaver 9"}'
        )
        assert isinstance(receive(ws), Welcome)


def test_newer_major_hello_with_new_fields_is_told_to_update(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        ws.send_text('{"type": "hello", "protocol_version": "2.0", "resume_token": "abc"}')
        reply = receive(ws)
        assert isinstance(reply, ErrorMessage) and reply.code == "incompatible_protocol"
        closes_with(ws, CLOSE_INCOMPATIBLE)


def test_cost_command_shows_the_budget(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="cost").model_dump_json())
        panel = receive(ws)
    assert isinstance(panel, Panel) and panel.rows[0] == ("Today", "$0.00 of $2.00")


def story_after(ws, count: int) -> list[StoryBlock]:  # type: ignore[no-untyped-def]
    blocks = [receive(ws) for _ in range(count)]
    assert all(isinstance(b, StoryBlock) for b in blocks)
    return blocks  # type: ignore[return-value]


def hello_after(ws, after_seq: int) -> ServerMessage:  # type: ignore[no-untyped-def]
    ws.send_text(Hello(protocol_version="1.0", after_seq=after_seq).model_dump_json())
    return receive(ws)


def test_backlog_on_hello(table: Table) -> None:
    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            hello(ws)
            for text in ("I look around", "I listen"):
                ws.send_text(Action(text=text).model_dump_json())
                blocks = [receive(ws), receive(ws), receive(ws)]
                assert isinstance(blocks[0], StoryBlock) and blocks[0].seq is not None
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello_after(ws, 0), Welcome)
            replay = story_after(ws, 4)
            assert [b.seq for b in replay] == [1, 2, 3, 4]
            assert replay[0].text == "I look around"
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello_after(ws, 2), Welcome)
            assert [b.seq for b in story_after(ws, 2)] == [3, 4]


def test_resync_edge_cases(table: Table) -> None:
    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            hello(ws)
            ws.send_text(Action(text="I look around").model_dump_json())
            for _ in range(3):
                receive(ws)
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello_after(ws, 99), Welcome)
            ws.send_text(Command(name="party").model_dump_json())
            assert isinstance(receive(ws), Panel)  # nothing replayed for a future seq
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello_after(ws, -5), Welcome)
            assert [b.seq for b in story_after(ws, 2)] == [1, 2]
