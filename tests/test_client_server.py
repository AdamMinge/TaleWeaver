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
from taleweaver_client.config import CredentialStore
from taleweaver_client.connection import ConnectionLostError, OpenRefusedError, PlayConnection
from taleweaver_client.server_check import check_server
from taleweaver_client.services import ClientServices
from taleweaver_client.ui.app import TaleWeaverApp
from taleweaver_client.ui.connect import ConnectScreen
from taleweaver_client.ui.games import GamesScreen
from taleweaver_client.ui.login import LoginScreen
from taleweaver_client.ui.new_game import NewGameScreen
from taleweaver_client.ui.play import PlayScreen
from taleweaver_protocol import (
    Action,
    Command,
    CommandCatalog,
    NewGameRequest,
    Panel,
    StatusLine,
)
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import UserRole
from textual.widgets import Input, OptionList, RichLog, Static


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


async def test_pilot_plays_against_the_real_server(tmp_path: Path) -> None:
    m = memory_app()
    await m.add_user()
    await m.publish_base_pack()
    async with serving(m.app) as base:
        services = ClientServices(
            store=CredentialStore(tmp_path / "credentials.json"),
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(110, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(200):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def field(selector: str, value: str) -> None:
                app.screen.query_one(selector, Input).value = value

            await until(lambda: isinstance(app.screen, ConnectScreen), "connect screen")
            field("#server", base)
            await pilot.click("#connect")
            await until(lambda: isinstance(app.screen, LoginScreen), "login screen")
            field("#username", "mira")
            field("#password", PASSWORD)
            await pilot.click("#login")
            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            await pilot.press("n")
            await until(
                lambda: (
                    isinstance(app.screen, NewGameScreen)
                    and app.screen.query_one("#packs", OptionList).option_count == 1
                ),
                "packs",
            )
            await pilot.press("enter")
            await until(
                lambda: app.screen.query_one("#archetypes", OptionList).option_count == 2, "classes"
            )
            app.screen.query_one("#archetypes", OptionList).focus()
            await pilot.press("enter")
            await until(lambda: app.screen.query_one("#hero", Input).has_focus, "names step")
            field("#hero", "Mira")
            field("#title", "Drowned Road")
            await pilot.click("#start")
            await until(
                lambda: (
                    isinstance(app.screen, PlayScreen)
                    and "Mira" in str(app.screen.query_one("#status", Static).render())
                ),
                "play screen",
            )

            def story() -> str:
                return "\n".join(
                    line.text for line in app.screen.query_one("#story", RichLog).lines
                )

            field("#input", "/party")
            app.screen.query_one("#input", Input).focus()
            await pilot.press("enter")
            await until(
                lambda: "HP" in str(app.screen.query_one("#panel", Static).render()), "party panel"
            )
            field("#input", "look around")
            await pilot.press("enter")
            await until(lambda: "game master isn't here yet" in story(), "placeholder reply")
            assert "▸ look around" in story()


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


async def test_pilot_plays_a_scripted_gm_turn(tmp_path: Path) -> None:
    from brain_builders import OPENING, TALK, plan
    from llm_fakes import ScriptedLLM
    from taleweaver_client.config import Credentials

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
        services = ClientServices(
            store=store,
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(110, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(200):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def story() -> str:
                return "\n".join(
                    line.text for line in app.screen.query_one("#story", RichLog).lines
                )

            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            await app.push_screen(PlayScreen(game_id, "Drowned Road"))
            await until(lambda: "You arrive in Wendt." in story(), "the opening")
            assert "Now at: Wendt" in story()
            app.screen.query_one("#input", Input).value = "I ask the ferryman"
            app.screen.query_one("#input", Input).focus()
            await pilot.press("enter")
            await until(lambda: "1) Take the marsh road" in story(), "the turn")
            shown = story()
            assert "▸ I ask the ferryman" in shown and "Mira — Presence" in shown
            assert "Old Haske: Wagons? Fools." in shown


async def test_pilot_tabs_and_notes_against_the_real_server(tmp_path: Path) -> None:
    from taleweaver_client.config import Credentials

    m = memory_app()
    game_id, token = await game_and_token(m)
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        services = ClientServices(
            store=store,
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(120, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(200):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def panel() -> str:
                return str(app.screen.query_one("#panel").render())

            def status() -> str:
                return str(app.screen.query_one("#status", Static).render())

            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            await app.push_screen(PlayScreen(game_id, "Drowned Road"))
            await until(lambda: "Mira L1 · HP 44/44" in status(), "the status bar")
            app.screen.query_one("#input", Input).value = "/note find the wagons"
            app.screen.query_one("#input", Input).focus()
            await pilot.press("enter")
            await until(lambda: "find the wagons" in panel(), "the noted reply")
            await pilot.press("alt+8")
            await until(lambda: "#1" in panel() and "8 Notes" in panel(), "the notes tab")
            await pilot.press("alt+1")
            await until(lambda: "Might" in panel(), "the stats tab")


async def test_pilot_fights_against_the_real_server(tmp_path: Path) -> None:
    from brain_builders import OPENING, foe, plan, start_combat
    from llm_fakes import ScriptedLLM
    from pack_builders import FIGHT_ENTRIES
    from taleweaver_client.config import Credentials
    from taleweaver_client.ui.fight import FightScreen
    from taleweaver_client.ui.loot import LootScreen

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
        services = ClientServices(
            store=store,
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(110, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(300):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def banner() -> str:
                screen = app.screen
                return (
                    str(screen.query_one("#tabs", Static).render())
                    if isinstance(screen, FightScreen)
                    else ""
                )

            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            play = PlayScreen(game_id, "Drowned Road")
            await app.push_screen(play)
            await until(
                lambda: (
                    "You arrive in Wendt."
                    in "\n".join(line.text for line in play.query_one("#story", RichLog).lines)
                ),
                "the opening",
            )
            play.query_one("#input", Input).value = "I walk on"
            play.query_one("#input", Input).focus()
            await pilot.press("enter")
            await until(lambda: isinstance(app.screen, FightScreen), "the fight screen")
            for _ in range(60):
                if "Victory" in banner():
                    break
                await pilot.press("1")  # the first action: attack the wolf
                await until(
                    lambda: not app.screen._waiting or "Victory" in banner(), "the next view"
                )  # type: ignore[attr-defined]
            assert "Victory" in banner()
            await pilot.press("enter")
            await until(lambda: isinstance(app.screen, LootScreen), "the loot screen")
            await pilot.press("enter")
            await until(lambda: app.screen is play, "back to the story")
            await until(
                lambda: (
                    "The wolf lies still"
                    in "\n".join(line.text for line in play.query_one("#story", RichLog).lines)
                ),
                "the aftermath",
            )
            told = "\n".join(line.text for line in play.query_one("#story", RichLog).lines)
    assert "+1 Potion" in told and "+5 gold" in told


async def test_pilot_shops_against_the_real_server(tmp_path: Path) -> None:
    from brain_builders import OPENING, plan
    from llm_fakes import ScriptedLLM
    from pack_builders import FIGHT_ENTRIES
    from taleweaver_client.config import Credentials
    from taleweaver_client.ui.shop import ShopScreen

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
        services = ClientServices(
            store=store,
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(110, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(300):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def told() -> str:
                return "\n".join(line.text for line in play.query_one("#story", RichLog).lines)

            async def type_line(text: str) -> None:
                play.query_one("#input", Input).value = text
                play.query_one("#input", Input).focus()
                await pilot.press("enter")

            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            play = PlayScreen(game_id, "Drowned Road")
            await app.push_screen(play)
            await until(lambda: "You arrive in Wendt." in told(), "the opening")
            await type_line("I look for a trader")
            await until(lambda: "Oda will trade" in told(), "the merchant")
            await type_line("/shop")
            await until(lambda: isinstance(app.screen, ShopScreen), "the shop screen")
            shop = app.screen
            await pilot.press("enter")  # one potion into the basket
            await until(lambda: shop._view.buys == {"potion": 1}, "the basket")  # type: ignore[attr-defined]
            await pilot.press("p")
            await until(lambda: "Mira buys Potion from Oda for 8 gold." in told(), "the trade line")
            await until(
                lambda: "42 gold" in str(play.query_one("#status", Static).render()), "purse"
            )
            await pilot.press("escape")
            await until(lambda: app.screen is play, "back to the story")


async def test_pilot_wears_gear_against_the_real_server(tmp_path: Path) -> None:
    from brain_builders import OPENING
    from fakes import memory_uow_factory
    from llm_fakes import ScriptedLLM
    from taleweaver_client.config import Credentials
    from taleweaver_client.ui.gear import GearScreen

    m = memory_app(llm=ScriptedLLM(list(OPENING), model="claude-opus-5-5"))
    game_id, token = await game_and_token(m)
    async with memory_uow_factory(m.store)() as uow:
        hero = await uow.party.hero(game_id)
        await uow.party.save(game_id, hero.model_copy(update={"hp": 20}))
        await uow.commit()
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        services = ClientServices(
            store=store,
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(110, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(300):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def told() -> str:
                return "\n".join(line.text for line in play.query_one("#story", RichLog).lines)

            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            play = PlayScreen(game_id, "Drowned Road")
            await app.push_screen(play)
            await until(lambda: "You arrive in Wendt." in told(), "the opening")
            play.query_one("#input", Input).value = "/gear"
            play.query_one("#input", Input).focus()
            await pilot.press("enter")
            await until(lambda: isinstance(app.screen, GearScreen), "the gear screen")
            await pilot.press("right", "enter")  # the bag's potion: drink it
            await until(lambda: "Mira drinks Potion: +10 HP." in told(), "the drink line")
            await pilot.press("escape")
            await until(lambda: app.screen is play, "back to the story")


async def test_pilot_levels_up_against_the_real_server(tmp_path: Path) -> None:
    from brain_builders import OPENING
    from fakes import memory_uow_factory
    from llm_fakes import ScriptedLLM
    from taleweaver_client.config import Credentials
    from taleweaver_client.ui.levelup import LevelUpScreen

    m = memory_app(llm=ScriptedLLM(list(OPENING), model="claude-opus-5-5"))
    game_id, token = await game_and_token(m)
    async with memory_uow_factory(m.store)() as uow:
        hero = await uow.party.hero(game_id)
        await uow.party.save(game_id, hero.model_copy(update={"attribute_points": 1}))
        await uow.commit()
    async with serving(m.app) as base:
        store = CredentialStore(tmp_path / "credentials.json")
        store.save(Credentials(server_url=base, username="mira", token=token))
        services = ClientServices(
            store=store,
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        app = TaleWeaverApp(services)
        async with app.run_test(size=(110, 40)) as pilot:

            async def until(condition: Callable[[], bool], what: str) -> None:
                for _ in range(300):
                    await pilot.pause(0.02)
                    if condition():
                        return
                raise AssertionError(f"timed out waiting for {what}")

            def told() -> str:
                return "\n".join(line.text for line in play.query_one("#story", RichLog).lines)

            await until(lambda: isinstance(app.screen, GamesScreen), "games screen")
            play = PlayScreen(game_id, "Drowned Road")
            await app.push_screen(play)
            await until(lambda: "You arrive in Wendt." in told(), "the opening")
            play.query_one("#input", Input).value = "/levelup"
            play.query_one("#input", Input).focus()
            await pilot.press("enter")
            await until(lambda: isinstance(app.screen, LevelUpScreen), "the level-up screen")
            screen = app.screen
            await pilot.press("plus")  # might, the first attribute
            await until(lambda: screen._view.raises == {"might": 1}, "the staged raise")  # type: ignore[attr-defined]
            await pilot.press("s")
            await until(lambda: "Mira: Might 4\u21925." in told(), "the saved line")
            await pilot.press("escape")
            await until(lambda: app.screen is play, "back to the story")
