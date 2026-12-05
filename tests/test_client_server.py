"""The real client against the real server (in-memory storage), in one process."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import uvicorn
from api_helpers import PASSWORD, MemoryApp, memory_app
from fastapi import FastAPI
from taleweaver_client.api import ApiClient
from taleweaver_client.config import Credentials, CredentialStore
from taleweaver_client.connection import ConnectionLostError, OpenRefusedError, PlayConnection
from taleweaver_client.server_check import check_server
from taleweaver_client.services import ClientServices
from taleweaver_client.term.launcher import Launcher
from taleweaver_client.term.play import PlaySession
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import (
    Action,
    Command,
    CommandCatalog,
    GameSummary,
    NewGameRequest,
    Panel,
    StatusLine,
)
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import UserRole
from term_helpers import ENTER, ESC, ScriptedUi, term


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


async def not_status(messages: AsyncIterator[Any]) -> AsyncIterator[Any]:
    """The server's messages without the status lines (and catalogues) it sends after
    everything."""
    async for message in messages:
        if not isinstance(message, StatusLine | CommandCatalog):
            yield message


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


async def game_and_token(m: MemoryApp, entries: str | None = None) -> tuple[UUID, str]:
    owner = await m.add_user()
    await (m.publish_base_pack(entries) if entries else m.publish_base_pack())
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
        first = await anext(not_status(conn.messages()))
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


PLAIN = Theme(DARK, color=False)
RIGHT = "\x1b[C"


def services_for(store: CredentialStore) -> ClientServices:
    return ClientServices(
        store=store,
        api_factory=ApiClient,
        connection_factory=PlayConnection.open,
        check_server=check_server,
    )


async def until(condition: Callable[[], bool], what: str, tries: int = 300) -> None:
    for _ in range(tries):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


class Inline:
    """The inline client's play session against a real server, driven by keys."""

    def __init__(self, io: Any, pipe: Any, story: Any, services: ClientServices) -> None:
        self.pipe, self.story_file = pipe, story
        self.session = PlaySession(services, io, PLAIN)
        self.task: asyncio.Task[None] | None = None

    def start(self, game: GameSummary, command: str = "") -> None:
        self.task = asyncio.create_task(self.session.run(game, command))

    def story(self) -> str:
        return str(self.story_file.getvalue())

    def screen(self) -> Any:
        return getattr(self.session, "_current", None)

    def prompting(self) -> bool:
        prompt = getattr(self.session, "_prompt", None)
        return prompt is not None and self.screen() is None and prompt._session.app.is_running

    async def type(self, line: str) -> None:
        await until(self.prompting, "the prompt")
        self.pipe.send_text(line + ENTER)
        await asyncio.sleep(0.05)

    async def press(self, keys: str) -> None:
        self.pipe.send_text(keys)
        await asyncio.sleep(0.15)

    async def leave(self) -> None:
        await self.type("/quit")
        assert self.task is not None
        await asyncio.wait_for(self.task, 5)


def summary(game_id: UUID) -> GameSummary:
    from datetime import UTC, datetime

    return GameSummary(
        id=game_id,
        title="Drowned Road",
        pack_id="base",
        hero_name="Mira",
        hero_level=1,
        last_played_at=datetime.now(UTC),
        status="active",
    )


async def test_the_inline_client_logs_in_starts_a_game_and_plays(tmp_path: Path) -> None:
    m = memory_app()
    await m.add_user()
    await m.publish_base_pack()
    async with serving(m.app) as base:
        services = services_for(CredentialStore(tmp_path / "credentials.json"))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services)
            played: list[GameSummary] = []

            async def play(game: GameSummary) -> None:
                played.append(game)
                inline.start(game)
                prompt = lambda: inline.session._prompt  # noqa: E731
                await until(  # connected: the first status line has come
                    lambda: inline.prompting() and prompt()._status is not None, "play"
                )
                await inline.type("/party")
                await until(lambda: "HP 44/44" in inline.story(), "the party card")
                await inline.type("look around")
                await until(lambda: "game master isn't here yet" in inline.story(), "the reply")
                await inline.leave()

            ui = ScriptedUi(
                base,
                ("enter", 0),
                "mira",
                PASSWORD,
                ("enter", 0),
                ("enter", 0),
                ("enter", 0),
                "Mira",
                "Drowned Road",
                "",
                "defaults",  # the options, as offered
            )
            await Launcher(services, ui, io.out, PLAIN, play).run()
    assert [g.title for g in played] == ["Drowned Road"]
    told = story.getvalue()
    assert "▸ You  look around" in told and "╭─ Party" in told


async def test_reopened_game_shows_the_story_so_far() -> None:
    m = memory_app()
    game_id, token = await game_and_token(m)
    async with serving(m.app) as base:
        conn, _ = await PlayConnection.open(base, token, game_id)
        await conn.send(Action(text="I look around"))
        stream = not_status(conn.messages())
        first = [await anext(stream) for _ in range(3)]
        await conn.close()
        assert [type(x).__name__ for x in first] == ["StoryBlock", "StoryBlock", "TurnDone"]
        again, _ = await PlayConnection.open(base, token, game_id)
        replay = not_status(again.messages())
        blocks = [await anext(replay) for _ in range(2)]
        await again.close()
    assert [(b.seq, b.kind) for b in blocks] == [(1, "player"), (2, "system")]  # type: ignore[union-attr]


async def test_the_inline_client_plays_a_scripted_gm_turn(tmp_path: Path) -> None:
    from brain_builders import OPENING, TALK, plan
    from llm_fakes import ScriptedLLM

    llm = ScriptedLLM(
        [
            *OPENING,
            plan(TALK),
            "@Old Haske: Wagons? Fools.\n[[suggestions]]\n- Take the marsh road",
        ],
        model="claude-opus-5-5",
    )
    m = memory_app(llm=llm)
    game_id, token = await game_and_token(m)
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services_for(store))
            inline.start(summary(game_id))
            await until(lambda: "You arrive in Wendt." in inline.story(), "the opening")
            assert "Now at: Wendt" in inline.story()
            await inline.type("I ask the ferryman")
            await until(lambda: " 1  Take the marsh road" in inline.story(), "the turn")
            shown = inline.story()
            assert "▸ You  I ask the ferryman" in shown and "Mira — Presence" in shown
            assert "❝ Old Haske  Wagons? Fools." in shown
            await inline.leave()


async def test_the_inline_client_tabs_and_notes(tmp_path: Path) -> None:
    m = memory_app()
    game_id, token = await game_and_token(m)
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        with term(rows=40, columns=120) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services_for(store))
            inline.start(summary(game_id))
            prompt = lambda: inline.session._prompt  # noqa: E731
            await until(lambda: inline.prompting() and prompt()._status is not None, "the status")
            await inline.type("/note find the wagons")
            await until(lambda: "find the wagons" in inline.story(), "the noted reply")
            await until(inline.prompting, "the prompt")
            await inline.press("\x1b8")  # Alt+8: the notes tab
            await until(lambda: "notes" in prompt().panel.panels, "the notes tab")
            await inline.press("\x1b1")  # Alt+1: stats
            await until(lambda: "stats" in prompt().panel.panels, "the stats tab")
            assert any("Might" in label for label, _ in prompt().panel.panels["stats"].rows)
            await inline.press(ESC)
            await inline.leave()


async def test_the_inline_client_fights(tmp_path: Path) -> None:
    from brain_builders import OPENING, foe, plan, start_combat
    from llm_fakes import ScriptedLLM
    from pack_builders import FIGHT_ENTRIES

    llm = ScriptedLLM(
        [
            *OPENING,
            plan(start_combat(foe("wolf"))),
            "A wolf slinks out of the reeds.",
            "The wolf lies still in the reeds.",
        ],
        model="claude-opus-5-5",
    )
    m = memory_app(llm=llm)
    game_id, token = await game_and_token(m, FIGHT_ENTRIES)
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services_for(store))
            inline.start(summary(game_id))
            await until(lambda: "You arrive in Wendt." in inline.story(), "the opening")
            await inline.type("I walk on")
            await until(lambda: getattr(inline.screen(), "kind", "") == "fight", "the fight")
            fight = inline.screen()
            for _ in range(60):
                if fight.over:
                    break
                await inline.press("1")  # the first action: attack the wolf
                await until(lambda: not fight.waiting or fight.over, "the next view")
            assert fight.view.outcome == "victory"
            await inline.press(ENTER)
            await until(lambda: getattr(inline.screen(), "kind", "") == "loot", "the loot")
            await inline.press(ENTER)
            await until(lambda: "The wolf lies still" in inline.story(), "the aftermath")
            told = inline.story()
            await inline.leave()
    assert "+1 Potion" in told and "+5 gold" in told


async def test_the_inline_client_shops(tmp_path: Path) -> None:
    from brain_builders import OPENING, plan
    from llm_fakes import ScriptedLLM
    from pack_builders import FIGHT_ENTRIES

    oda = {
        "op": "create_entity",
        "id": "oda",
        "kind": "person",
        "name": "Oda",
        "summary": "a trader",
        "secret": False,
        "attitude": "neutral",
        "place": "wendt",
        "template": "",
    }
    wares = {
        "op": "open_shop",
        "merchant": "oda",
        "stock": [{"item": "potion", "count": 3}],
        "reason": "market",
    }
    llm = ScriptedLLM(
        [*OPENING, plan(oda, wares), "Oda lays out her wares."], model="claude-opus-5-5"
    )
    m = memory_app(llm=llm)
    game_id, token = await game_and_token(m, FIGHT_ENTRIES)
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services_for(store))
            inline.start(summary(game_id))
            await until(lambda: "You arrive in Wendt." in inline.story(), "the opening")
            await inline.type("I look for a trader")
            await until(lambda: "Oda will trade" in inline.story(), "the merchant")
            await inline.type("/shop")
            await until(lambda: getattr(inline.screen(), "kind", "") == "shop", "the shop")
            shop = inline.screen()
            await inline.press(ENTER)  # one potion into the basket
            await until(lambda: shop.view.buys == {"potion": 1}, "the basket")
            await inline.press("p")
            await until(
                lambda: "Mira buys Potion from Oda for 8 gold." in inline.story(), "the trade"
            )
            await until(lambda: "42 gold" in shop.status_line().plain, "the purse")
            await inline.press(ESC)
            await until(inline.prompting, "back to the story")
            await inline.leave()


async def test_the_inline_client_wears_gear(tmp_path: Path) -> None:
    from brain_builders import OPENING
    from fakes import memory_uow_factory
    from llm_fakes import ScriptedLLM

    m = memory_app(llm=ScriptedLLM(list(OPENING), model="claude-opus-5-5"))
    game_id, token = await game_and_token(m)
    async with memory_uow_factory(m.store)() as uow:
        hero = await uow.party.hero(game_id)
        await uow.party.save(game_id, hero.model_copy(update={"hp": 20}))
        await uow.commit()
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services_for(store))
            inline.start(summary(game_id))
            await until(lambda: "You arrive in Wendt." in inline.story(), "the opening")
            await inline.type("/gear")
            await until(lambda: getattr(inline.screen(), "kind", "") == "gear", "the gear screen")
            await inline.press(RIGHT + ENTER)  # the bag's potion: drink it
            await until(lambda: "Mira drinks Potion: +10 HP." in inline.story(), "the drink line")
            await inline.press(ESC)
            await until(inline.prompting, "back to the story")
            await inline.leave()


async def test_the_inline_client_levels_up(tmp_path: Path) -> None:
    from brain_builders import OPENING
    from fakes import memory_uow_factory
    from llm_fakes import ScriptedLLM

    m = memory_app(llm=ScriptedLLM(list(OPENING), model="claude-opus-5-5"))
    game_id, token = await game_and_token(m)
    async with memory_uow_factory(m.store)() as uow:
        hero = await uow.party.hero(game_id)
        await uow.party.save(game_id, hero.model_copy(update={"attribute_points": 1}))
        await uow.commit()
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services_for(store))
            inline.start(summary(game_id))
            await until(lambda: "You arrive in Wendt." in inline.story(), "the opening")
            await inline.type("/levelup")
            await until(
                lambda: getattr(inline.screen(), "kind", "") == "levelup", "the level-up screen"
            )
            screen = inline.screen()
            await inline.press("+")  # might, the first attribute
            await until(lambda: screen.view.raises == {"might": 1}, "the staged raise")
            await inline.press("s")
            await until(lambda: "Mira: Might 4\u21925." in inline.story(), "the saved line")
            await inline.press(ESC)
            await until(inline.prompting, "back to the story")
            await inline.leave()


async def test_the_inline_client_plays_a_shop_scenario(tmp_path: Path) -> None:
    from llm_fakes import ScriptedLLM
    from pack_builders import FIGHT_ENTRIES
    from taleweaver_server.domain.models import UserRole
    from test_sandbox_play import Scenarios

    llm = ScriptedLLM([], model="claude-opus-5-5")  # any model call would fail the test
    m = memory_app(llm=llm, scenarios=Scenarios())
    await m.add_user("root", role=UserRole.ADMIN)
    await m.publish_base_pack(FIGHT_ENTRIES)
    async with serving(m.app) as base:
        services = services_for(CredentialStore(tmp_path / "credentials.json"))
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services)
            played: list[tuple[GameSummary, str]] = []

            async def play(game: GameSummary, command: str = "") -> None:
                played.append((game, command))
                inline.start(game, command)
                await until(lambda: getattr(inline.screen(), "kind", "") == "shop", "the shop")
                assert "TEST" in str(inline.session._prompt._extra)
                await inline.press(ESC)
                await inline.leave()

            ui = ScriptedUi(base, ("enter", 0), "root", PASSWORD, ("enter", 1))  # then Esc
            launcher = Launcher(services, ui, io.out, PLAIN, play, sandbox=True)
            await launcher.run()
    assert [(g.title, g.sandbox, c) for g, c in played] == [("Shop · potions", True, "/shop haske")]
    assert llm.calls == [] and not launcher.failed
