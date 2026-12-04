"""The play WebSocket, end to end over the real app (in-memory storage)."""

import asyncio
from dataclasses import dataclass, replace
from uuid import UUID

import pytest
from api_helpers import PASSWORD, MemoryApp, memory_app
from brain_builders import OPENING, TALK, foe, plan, start_combat
from fakes import memory_uow_factory
from llm_fakes import ScriptedLLM
from pack_builders import BASE_ENTRIES, FIGHT_ENTRIES
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from taleweaver_protocol import (
    CLOSE_BAD_HANDSHAKE,
    CLOSE_INCOMPATIBLE,
    CLOSE_NOT_FOUND,
    CLOSE_REPLACED,
    CLOSE_UNAUTHORIZED,
    PROTOCOL_VERSION,
    Action,
    Command,
    CommandCatalog,
    ErrorMessage,
    GearIntent,
    Hello,
    LevelUpIntent,
    NarrationChunk,
    Notice,
    Panel,
    ScreenIntent,
    ScreenState,
    ServerMessage,
    ShopIntent,
    StatusLine,
    StoryBlock,
    TurnDone,
    Welcome,
    parse_server_message,
)
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.llm import LLMUnavailableError


@dataclass
class Table:
    m: MemoryApp
    game_id: UUID
    token: str

    def url(self, game_id: UUID | None = None) -> str:
        return f"/api/v1/games/{game_id or self.game_id}/play"

    def headers(self, token: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token or self.token}"}


async def _setup(llm: ScriptedLLM | None = None, entries: str = BASE_ENTRIES) -> Table:
    m = memory_app(llm=llm)
    owner = await m.add_user()
    await m.add_user("bob")
    await m.publish_base_pack(entries)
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


def receive_any(ws) -> ServerMessage:  # type: ignore[no-untyped-def]
    return parse_server_message(ws.receive_text())


def receive(ws) -> ServerMessage:  # type: ignore[no-untyped-def]
    """The next message that isn't a status line (most tests don't care about those)."""
    while isinstance(message := receive_any(ws), StatusLine | CommandCatalog):
        pass
    return message


def hello(ws, version: str = PROTOCOL_VERSION) -> ServerMessage:  # type: ignore[no-untyped-def]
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
        ws.send_text(Command(name="/inventory").model_dump_json())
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


def test_a_client_without_the_fight_screen_is_told_to_update(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        reply = hello(ws, "1.3")  # it would skip the fight screen and be stuck in a fight
        assert isinstance(reply, ErrorMessage) and reply.code == "incompatible_protocol"
        assert "update" in reply.message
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
            '{"type": "hello", "protocol_version": "1.9", "after_seq": 0, "client": "taleweaver 9"}'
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
    ws.send_text(Hello(protocol_version=PROTOCOL_VERSION, after_seq=after_seq).model_dump_json())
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


# --- the game master on the connection ------------------------------------------------


def gm_table(*replies: object) -> tuple[Table, ScriptedLLM]:
    llm = ScriptedLLM(list(replies), model="claude-opus-5-5")
    return asyncio.run(_setup(llm)), llm


def until_done(ws) -> list[ServerMessage]:  # type: ignore[no-untyped-def]
    """Everything up to and including the turn's TurnDone (or an error)."""
    seen = [receive(ws)]
    while not isinstance(seen[-1], TurnDone | ErrorMessage):
        seen.append(receive(ws))
    return seen


def shape(messages: list[ServerMessage]) -> list[str]:
    """The kinds of message in order, runs of the same kind collapsed."""
    kinds: list[str] = []
    for m in messages:
        if not kinds or kinds[-1] != m.type:
            kinds.append(m.type)
    return kinds


def test_connect_runs_the_opening_once() -> None:
    table, llm = gm_table(*OPENING)
    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello(ws), Welcome)
            opening = until_done(ws)
        assert shape(opening) == ["narration_chunk", "story", "turn_done"]
        blocks = [m for m in opening if isinstance(m, StoryBlock)]
        assert [b.kind for b in blocks] == ["change", "narration"]
        calls = len(llm.calls)
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello(ws), Welcome)
            assert [b.seq for b in story_after(ws, 2)] == [b.seq for b in blocks]
            ws.send_text(Command(name="party").model_dump_json())
            assert isinstance(receive(ws), Panel)  # no second opening
        assert len(llm.calls) == calls


def test_action_streams_then_commits() -> None:
    table, _ = gm_table(*OPENING, plan(TALK), "You ask about the wagons.")
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        until_done(ws)
        ws.send_text(Action(text="ask the ferryman").model_dump_json())
        turn = until_done(ws)
    assert shape(turn) == ["narration_chunk", "story", "turn_done"]
    assert "".join(m.text for m in turn if isinstance(m, NarrationChunk)) == (
        "You ask about the wagons."
    )
    blocks = [m for m in turn if isinstance(m, StoryBlock)]
    assert [b.kind for b in blocks] == ["player", "roll", "narration"]
    seqs = [b.seq or 0 for b in blocks]
    assert seqs == sorted(seqs) and seqs[0] > 0


def test_gm_errors_become_error_messages_and_keep_the_connection() -> None:
    table, _ = gm_table(*OPENING, plan(), ("chunks", ["Rain "], LLMUnavailableError()))
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        until_done(ws)
        ws.send_text(Action(text="I wait").model_dump_json())
        turn = until_done(ws)
        ws.send_text(Command(name="party").model_dump_json())
        still_here = receive(ws)
    assert isinstance(turn[0], NarrationChunk) and turn[0].text == "Rain "
    error = turn[-1]
    assert isinstance(error, ErrorMessage) and error.code == "gm_unavailable"
    assert "try again" in error.message
    assert isinstance(still_here, Panel)


def test_spend_limit_message() -> None:
    from decimal import Decimal
    from uuid import uuid4

    from fakes import memory_uow_factory
    from taleweaver_server.domain.llm import LLMUsage
    from taleweaver_server.domain.models import UsageRecord

    table, llm = gm_table()

    async def overspend() -> None:
        async with memory_uow_factory(table.m.store)() as uow:
            owner = await uow.users.by_username("mira")
            assert owner is not None
            await uow.usage.add(
                UsageRecord(
                    id=uuid4(),
                    user_id=owner.id,
                    game_id=None,
                    role="decide",
                    provider="anthropic",
                    model="claude-opus-5-5",
                    usage=LLMUsage(1, 1),
                    cost_usd=Decimal("9"),
                    created_at=table.m.clock.now,
                )
            )
            await uow.commit()

    asyncio.run(overspend())
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        opening = receive(ws)  # the opening can't start either
        ws.send_text(Action(text="I wait").model_dump_json())
        action = receive(ws)
    for refused in (opening, action):
        assert isinstance(refused, ErrorMessage) and refused.code == "spend_limit"
        assert "resets at 00:00 UTC" in refused.message
    assert llm.calls == []


def test_retry_command_retells() -> None:
    table, _ = gm_table(*OPENING, "Wendt again.")
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        until_done(ws)
        ws.send_text(Command(name="retry").model_dump_json())
        retold = until_done(ws)
    blocks = [(m.kind, m.text) for m in retold if isinstance(m, StoryBlock)]
    assert blocks == [("system", "Retold:"), ("narration", "Wendt again.")]


def test_retry_without_a_model_says_the_gm_is_off(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="/retry").model_dump_json())
        reply = receive(ws)
    assert isinstance(reply, ErrorMessage) and reply.code == "gm_off"


async def test_backlog_reads_committed_blocks_without_waiting_for_a_turn() -> None:
    """A reconnect attaches before it reads the backlog, so a running turn's blocks reach
    it either way (committed before the read: in the backlog; after: through the sink).
    It must not hold a pooled connection waiting for the turn's lock."""
    from builders import at
    from fakes import memory_uow_factory
    from taleweaver_server.domain.models import NewBlock

    table = await _setup()
    commands = table.m.services.play_commands
    async with memory_uow_factory(table.m.store)() as uow:
        await uow.lock_game(table.game_id)  # a turn in progress
        await uow.story.append(
            table.game_id, 1, [NewBlock(kind="narration", text="Mid-turn")], at(1)
        )
        backlog = await asyncio.wait_for(commands.backlog(table.game_id, 0), timeout=1)
        assert backlog == []  # only what is committed


def test_a_turn_streaming_during_the_handshake_never_precedes_welcome(table: Table) -> None:
    sessions = table.m.app.state.sessions
    attach = sessions.attach

    async def attach_mid_turn(game_id, ws):  # type: ignore[no-untyped-def]
        await attach(game_id, ws)
        await sessions.send(game_id, NarrationChunk(text="Rain "))  # the running turn

    sessions.attach = attach_mid_turn
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        assert isinstance(hello(ws), Welcome)
        assert isinstance(receive(ws), NarrationChunk)


class FakeSocket:
    def __init__(self, broken: bool = False) -> None:
        self.sent: list[str] = []
        self.closed: int | None = None
        self.broken = broken

    async def send_text(self, text: str) -> None:
        if self.broken:
            raise RuntimeError("Cannot call send once a close message has been sent")
        self.sent.append(text)

    async def close(self, code: int = 1000) -> None:
        self.closed = code


async def test_sessions_send_reaches_the_current_socket() -> None:
    from uuid import uuid4

    from taleweaver_server.entrypoints.api.sessions import PlaySessions, SessionSink

    sessions, game_id = PlaySessions(), uuid4()
    first, second = FakeSocket(), FakeSocket()
    await sessions.attach(game_id, first)  # type: ignore[arg-type]
    await sessions.attach(game_id, second)  # type: ignore[arg-type]
    assert first.closed == CLOSE_REPLACED
    sink = SessionSink(sessions, game_id)
    await sink.chunk("Rain")
    await sink.send(TurnDone())
    assert [parse_server_message(t).type for t in second.sent] == ["narration_chunk", "turn_done"]
    assert len(first.sent) == 1  # only the takeover notice
    sessions.detach(game_id, second)  # type: ignore[arg-type]
    await sessions.send(game_id, TurnDone())  # nothing attached: nothing happens
    broken = FakeSocket(broken=True)
    await sessions.attach(game_id, broken)  # type: ignore[arg-type]
    await sessions.send(game_id, TurnDone())  # a dead socket doesn't raise


async def test_taking_over_a_socket_that_already_dropped_does_not_fail() -> None:
    from uuid import uuid4

    from taleweaver_server.entrypoints.api.sessions import PlaySessions

    class Dropped(FakeSocket):
        async def send_text(self, text: str) -> None:
            raise WebSocketDisconnect(1006)  # what a dead client's socket raises on send

    sessions, game_id = PlaySessions(), uuid4()
    await sessions.attach(game_id, Dropped())  # type: ignore[arg-type]
    fresh = FakeSocket()
    await sessions.attach(game_id, fresh)  # type: ignore[arg-type]
    await sessions.send(game_id, TurnDone())
    assert [parse_server_message(t).type for t in fresh.sent] == ["turn_done"]


def test_connect_shows_previously_after_the_backlog() -> None:
    from fakes import memory_uow_factory

    table, _ = gm_table(*OPENING, plan(), "You wait.")

    async def recap_ready() -> None:
        async with memory_uow_factory(table.m.store)() as uow:
            s = await uow.games.get_state(table.game_id)
            await uow.games.save_state(
                s.model_copy(update={"recap": "Rain fell.", "recap_turn": 1})
            )
            await uow.commit()

    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            hello(ws)
            until_done(ws)  # the opening
            ws.send_text(Action(text="I wait").model_dump_json())
            until_done(ws)
        asyncio.run(recap_ready())
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello(ws), Welcome)
            seen = [receive(ws) for _ in range(5)]  # opening 2 + turn 2 blocks, then the recap
            ws.send_text(Command(name="party").model_dump_json())
            assert isinstance(receive(ws), Panel)
    recap = seen[-1]
    assert isinstance(recap, StoryBlock) and recap.text == "Previously: Rain fell."
    assert all(isinstance(m, StoryBlock) for m in seen)


def test_the_app_warms_the_embedder_at_start() -> None:
    class Warmable:
        warmed = False

        async def embed(self, texts):  # type: ignore[no-untyped-def]
            return []

        async def embed_query(self, text):  # type: ignore[no-untyped-def]
            return []

        async def warm(self) -> None:
            Warmable.warmed = True

    table = asyncio.run(_setup())
    table.m.app.state.services = replace(table.m.services, embedder=Warmable())
    with TestClient(table.m.app):
        pass
    assert Warmable.warmed


def test_bad_command_arguments_keep_the_connection(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="sheet", args=["nobody"]).model_dump_json())
        bad = receive(ws)
        ws.send_text(Command(name="party").model_dump_json())
        still_here = receive(ws)
    assert isinstance(bad, ErrorMessage) and bad.code == "bad_command"
    assert isinstance(still_here, Panel)


def test_status_line_after_welcome_and_each_turn() -> None:
    coin = {"op": "give_coin", "size": "small", "reason": "a tip"}
    table, _ = gm_table(*OPENING, plan(coin), "You get a tip.")
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        assert isinstance(hello(ws), Welcome)
        opening = [receive_any(ws) for _ in range(5)]  # chunks, 2 blocks, TurnDone, status
        while not isinstance(opening[-1], StatusLine):
            opening.append(receive_any(ws))
        first = opening[-1]
        assert isinstance(first, StatusLine)
        assert (first.hero, first.coins, first.currency, first.place) == (
            "Mira",
            50,
            "gold",
            "Wendt",
        )
        ws.send_text(Action(text="I ask for a tip").model_dump_json())
        turn = [receive_any(ws)]
        while not isinstance(turn[-1], StatusLine):
            turn.append(receive_any(ws))
    assert isinstance(turn[-2], TurnDone)
    after = turn[-1]
    assert isinstance(after, StatusLine) and after.coins > 50


def test_status_line_after_a_command(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        assert isinstance(hello(ws, "1.7"), Welcome)  # 1.7: no catalogue between them
        assert isinstance(receive_any(ws), StatusLine)  # after the (empty) start-up
        ws.send_text(Command(name="party").model_dump_json())
        assert isinstance(receive_any(ws), Panel)
        assert isinstance(receive_any(ws), StatusLine)


# --- fights on the connection ---------------------------------------------------------

WOLF_TURN = (plan(start_combat(foe("wolf"))), "A wolf slinks out of the reeds.")


def fight_table(*replies: object) -> tuple[Table, ScriptedLLM]:
    llm = ScriptedLLM([*OPENING, *replies], model="claude-opus-5-5")
    return asyncio.run(_setup(llm, FIGHT_ENTRIES)), llm


def intent(ws, label: str) -> ServerMessage:  # type: ignore[no-untyped-def]
    """Pick the first choice starting with `label` on the screen last seen."""
    intent = ScreenIntent(screen="fight", choice=fight_choices[label], step=fight_step[0])
    ws.send_text(intent.model_dump_json())
    return receive(ws)


fight_choices: dict[str, int] = {}
fight_step = [0]


def remember(screen: ServerMessage) -> ScreenState:
    assert isinstance(screen, ScreenState)
    fight_choices.clear()
    fight_step[0] = screen.view.step
    for c in reversed(screen.view.choices):
        fight_choices[c.label.split()[0]] = c.index
    return screen


def start_fight(ws) -> ScreenState:  # type: ignore[no-untyped-def]
    hello(ws)
    until_done(ws)  # the opening
    ws.send_text(Action(text="I walk on").model_dump_json())
    turn = until_done(ws)
    assert isinstance(turn[-1], TurnDone)
    screen = receive_any(ws)  # straight after the turn, before the status line
    assert isinstance(receive_any(ws), StatusLine)
    return remember(screen)


def test_a_fight_from_start_to_victory_over_the_wire() -> None:
    table, llm = fight_table(*WOLF_TURN, "The wolf lies still.")
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        screen = start_fight(ws)
        assert screen.view.actor == "Mira" and screen.view.outcome == ""
        for _ in range(100):
            screen = remember(intent(ws, "Attack"))
            if screen.view.outcome:
                break
        assert screen.view.outcome == "victory" and screen.view.choices == []
        loot = receive(ws)  # what was won, before the aftermath
        aftermath = until_done(ws)
        status = receive_any(ws)
    assert shape(aftermath) == ["narration_chunk", "story", "turn_done"]
    blocks = [m for m in aftermath if isinstance(m, StoryBlock)]
    assert [(b.kind, b.text) for b in blocks] == [
        ("change", "+25 XP"),
        ("change", "+1 Potion"),
        ("change", "+5 gold"),
        ("narration", "The wolf lies still."),
    ]
    assert isinstance(status, StatusLine) and status.coins == 55
    assert isinstance(loot, ScreenState) and loot.screen == "loot"
    assert [(i.name, i.count) for i in loot.view.items] == [("Potion", 1)]  # type: ignore[union-attr]
    assert [call.role for call, _ in llm.calls][-1] == "aftermath"


def test_reconnecting_mid_fight_shows_the_fight() -> None:
    table, _ = fight_table(*WOLF_TURN)
    with TestClient(table.m.app) as client:
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            first = start_fight(ws)
        with client.websocket_connect(table.url(), headers=table.headers()) as ws:
            assert isinstance(hello_after(ws, 99), Welcome)
            again = remember(receive_any(ws))  # no backlog: the fight, then the status
            assert isinstance(receive_any(ws), StatusLine)
            assert again.view.combatants == first.view.combatants
            assert again.view.choices == first.view.choices
            after = intent(ws, "Defend")
    assert isinstance(after, ScreenState)


def test_bad_intents_keep_the_connection() -> None:
    table, _ = fight_table(*WOLF_TURN)
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        until_done(ws)
        ws.send_text(ScreenIntent(screen="fight", choice=0, step=0).model_dump_json())
        no_fight = receive(ws)
        ws.send_text(Action(text="I walk on").model_dump_json())
        until_done(ws)
        remember(receive(ws))
        ws.send_text(ScreenIntent(screen="fight", choice=99, step=fight_step[0]).model_dump_json())
        out_of_range = receive(ws)
        ws.send_text(Command(name="party").model_dump_json())
        still_here = receive(ws)
        after = intent(ws, "Defend")
    assert isinstance(no_fight, ErrorMessage) and no_fight.code == "bad_intent"
    assert "no fight" in no_fight.message
    assert isinstance(out_of_range, ErrorMessage) and out_of_range.code == "bad_intent"
    assert isinstance(still_here, Panel) and isinstance(after, ScreenState)


def test_free_text_during_a_fight_is_refused() -> None:
    table, llm = fight_table(*WOLF_TURN)
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        start_fight(ws)
        asked = len(llm.calls)
        ws.send_text(Action(text="I run away").model_dump_json())
        refused = receive(ws)
        ws.send_text(Command(name="retry").model_dump_json())
        no_retry = receive(ws)
    assert isinstance(refused, ErrorMessage) and refused.code == "turn_refused"
    assert "fight screen" in refused.message
    assert isinstance(no_retry, ErrorMessage) and "Not during a fight" in no_retry.message
    assert len(llm.calls) == asked


# --- shops on the connection ----------------------------------------------------------


async def _shop_setup() -> Table:
    from taleweaver_server.domain.world import Entity, EntityKind

    table = await _setup(entries=FIGHT_ENTRIES)
    factory = memory_uow_factory(table.m.store)
    async with factory() as uow:
        state = await uow.games.get_state(table.game_id)
        await uow.games.save_state(state.model_copy(update={"location_id": "wendt"}))
        for id, kind, name, extra in (
            ("wendt", EntityKind.PLACE, "Wendt", {}),
            ("oda", EntityKind.PERSON, "Oda", {"place_id": "wendt", "shop": {"potion": 3}}),
        ):
            await uow.entities.put(
                Entity(
                    game_id=table.game_id,
                    id=id,
                    kind=kind,
                    name=name,
                    summary="-",
                    created_turn=0,
                    updated_turn=0,
                    **extra,
                )
            )
        await uow.commit()
    return table


def test_shop_over_the_wire() -> None:
    table = asyncio.run(_shop_setup())
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="shop").model_dump_json())
        opened = receive(ws)
        ws.send_text(
            ShopIntent(merchant="oda", action="look", buys={"potion": 2}).model_dump_json()
        )
        looked = receive(ws)
        ws.send_text(ShopIntent(merchant="oda", action="pay", buys={"potion": 2}).model_dump_json())
        line, paid, status = receive(ws), receive(ws), receive_any(ws)
        ws.send_text(ShopIntent(merchant="oda", action="pay", buys={"potion": 9}).model_dump_json())
        refused = receive(ws)
        ws.send_text(Command(name="party").model_dump_json())
        still_here = receive(ws)
    assert isinstance(opened, ScreenState) and opened.screen == "shop"
    assert isinstance(looked, ScreenState) and looked.view.total == 16  # type: ignore[union-attr]
    assert (
        isinstance(line, StoryBlock)
        and line.text == "Mira buys Potion \u00d72 from Oda for 16 gold."
    )
    assert isinstance(paid, ScreenState) and paid.view.done == line.text  # type: ignore[union-attr]
    assert isinstance(status, StatusLine) and status.coins == 34
    assert isinstance(refused, ErrorMessage) and refused.code == "bad_intent"
    assert isinstance(still_here, Panel)


def test_shop_command_refusal_is_a_bad_command(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="shop").model_dump_json())
        reply = receive(ws)
    assert isinstance(reply, ErrorMessage) and reply.code == "bad_command"
    assert reply.message == "No merchant here."


def test_gear_over_the_wire() -> None:
    table = asyncio.run(_setup(entries=FIGHT_ENTRIES))
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="gear").model_dump_json())
        opened = receive(ws)
        ws.send_text(
            GearIntent(member="hero", action="take_off", slot="main_hand").model_dump_json()
        )
        line, changed, status = receive(ws), receive(ws), receive_any(ws)
        ws.send_text(GearIntent(member="hero", action="wear", item="axe").model_dump_json())
        refused = receive(ws)
    assert isinstance(opened, ScreenState) and opened.screen == "gear"
    assert isinstance(line, StoryBlock) and line.text == "Mira takes off Sword."
    assert isinstance(changed, ScreenState) and changed.view.done == line.text  # type: ignore[union-attr]
    assert isinstance(status, StatusLine)
    assert isinstance(refused, ErrorMessage) and refused.code == "bad_intent"


async def _levelled_setup() -> Table:
    table = await _setup(entries=FIGHT_ENTRIES)
    async with memory_uow_factory(table.m.store)() as uow:
        hero = await uow.party.hero(table.game_id)
        await uow.party.save(table.game_id, hero.model_copy(update={"attribute_points": 1}))
        await uow.commit()
    return table


def test_levelup_over_the_wire() -> None:
    table = asyncio.run(_levelled_setup())
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        ws.send_text(Command(name="levelup").model_dump_json())
        opened = receive(ws)
        intent = LevelUpIntent(member="hero", action="look", raises={"might": 1})
        ws.send_text(intent.model_dump_json())
        looked = receive(ws)
        ws.send_text(intent.model_copy(update={"action": "save"}).model_dump_json())
        line, saved = receive(ws), receive(ws)
        ws.send_text(Command(name="camp").model_dump_json())
        camp = receive(ws)
    assert isinstance(opened, ScreenState) and opened.screen == "levelup"
    assert isinstance(looked, ScreenState) and looked.view.attribute_points == 0  # type: ignore[union-attr]
    assert isinstance(line, StoryBlock) and line.text == "Mira: Might 4\u21925."
    assert isinstance(saved, ScreenState) and saved.view.done == line.text  # type: ignore[union-attr]
    assert isinstance(camp, ScreenState) and camp.screen == "camp"


@pytest.mark.parametrize("how", ["disable", "reset"])
def test_a_disabled_or_reset_player_is_closed_on_their_next_message(table: Table, how: str) -> None:
    from taleweaver_server.domain.models import UserRole

    admin = asyncio.run(table.m.add_user("root", role=UserRole.ADMIN))

    async def act() -> None:
        services = table.m.services
        if how == "disable":
            await services.set_disabled.execute(admin, "mira", True)
        else:
            await services.reset_password.execute(admin, "mira", "a brand new password")

    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        hello(ws)
        asyncio.run(act())
        ws.send_text(Action(text="I keep playing").model_dump_json())
        refused = receive(ws)
        assert isinstance(refused, ErrorMessage) and refused.code == "unauthorized"
        closes_with(ws, CLOSE_UNAUTHORIZED)


def test_a_1_8_client_gets_the_catalogue_and_again_only_when_it_changes(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        ws.send_text(Hello(protocol_version=PROTOCOL_VERSION).model_dump_json())
        seen = [receive_any(ws) for _ in range(3)]  # welcome, status, catalogue (in some order)
        catalogs = [m for m in seen if isinstance(m, CommandCatalog)]
        assert len(catalogs) == 1 and "sheet" in {e.name for e in catalogs[0].commands}
        ws.send_text(Command(name="party").model_dump_json())
        after = [receive_any(ws), receive_any(ws)]  # the panel and a status: nothing changed
        assert not [m for m in after if isinstance(m, CommandCatalog)]


def test_a_1_7_client_never_gets_a_catalogue(table: Table) -> None:
    with (
        TestClient(table.m.app) as client,
        client.websocket_connect(table.url(), headers=table.headers()) as ws,
    ):
        ws.send_text(Hello(protocol_version="1.7").model_dump_json())
        seen = [receive_any(ws), receive_any(ws)]
        ws.send_text(Command(name="party").model_dump_json())
        seen += [receive_any(ws), receive_any(ws)]
    assert not [m for m in seen if isinstance(m, CommandCatalog)]
