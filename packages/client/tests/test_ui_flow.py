from pathlib import Path

from client_fakes import PASSWORD, FakeServer, a_game, fake_services
from taleweaver_client.api import ApiError
from taleweaver_client.config import Credentials
from taleweaver_client.server_check import ServerCheck
from taleweaver_client.ui.app import TaleWeaverApp
from taleweaver_client.ui.connect import ConnectScreen
from taleweaver_client.ui.games import GamesScreen
from taleweaver_client.ui.login import LoginScreen
from taleweaver_client.ui.play import PlayScreen
from taleweaver_protocol import PackInfo
from textual.pilot import Pilot
from textual.widgets import Input, OptionList, Static, TextArea

SERVER = "https://tw.example"


async def settle(pilot: Pilot[None]) -> None:
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def type_into(app: TaleWeaverApp, selector: str, value: str) -> None:
    app.screen.query_one(selector, Input).value = value


def text_of(app: TaleWeaverApp, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


async def test_first_run_connect_then_login_lands_on_games(tmp_path: Path) -> None:
    server = FakeServer(games=[a_game()])
    services = fake_services(tmp_path, server)
    app = TaleWeaverApp(services)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        assert isinstance(app.screen, ConnectScreen)
        type_into(app, "#server", SERVER)
        await pilot.click("#connect")
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        type_into(app, "#username", "mira")
        type_into(app, "#password", PASSWORD)
        await pilot.click("#login")
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)
        options = app.screen.query_one("#games", OptionList)
        assert options.option_count == 1
        assert "Drowned Road" in str(options.get_option_at_index(0).prompt)
    saved = services.store.load()
    assert saved is not None and (saved.server_url, saved.username) == (SERVER, "mira")
    assert saved.token is not None


async def test_redeem_invite_tab_creates_account(tmp_path: Path) -> None:
    server = FakeServer()
    app = TaleWeaverApp(fake_services(tmp_path, server, Credentials(server_url=SERVER)))
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        app.screen.show_invite_tab()
        await pilot.pause()
        type_into(app, "#code", "INVITE")
        type_into(app, "#new-username", "newbie")
        type_into(app, "#new-password", "a long password")
        await pilot.click("#redeem")
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)
        assert "No games yet" in text_of(app, "#empty")
    assert "newbie" in server.passwords


async def test_expired_token_goes_to_login_with_notice(tmp_path: Path) -> None:
    services = fake_services(
        tmp_path, FakeServer(), Credentials(server_url=SERVER, username="mira", token="stale")
    )
    app = TaleWeaverApp(services)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        assert "Please log in again." in text_of(app, "#error")
    saved = services.store.load()
    assert saved is not None and saved.token is None and saved.username == "mira"


async def test_wrong_password_shows_message(tmp_path: Path) -> None:
    app = TaleWeaverApp(fake_services(tmp_path, FakeServer(), Credentials(server_url=SERVER)))
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        type_into(app, "#username", "mira")
        type_into(app, "#password", "wrong wrong")
        await pilot.click("#login")
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        assert "wrong username or password" in text_of(app, "#error")


async def logged_in_app(tmp_path: Path, server: FakeServer) -> TaleWeaverApp:
    token = server.issue("mira").token
    return TaleWeaverApp(
        fake_services(
            tmp_path, server, Credentials(server_url=SERVER, username="mira", token=token)
        )
    )


async def test_new_game_wizard_creates_and_opens_play(tmp_path: Path) -> None:
    server = FakeServer()
    app = await logged_in_app(tmp_path, server)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        app.screen.query_one("#packs", OptionList).highlighted = 0
        await pilot.press("enter")
        await settle(pilot)
        app.screen.query_one("#archetypes", OptionList).highlighted = 1
        app.screen.query_one("#archetypes", OptionList).focus()
        await pilot.press("enter")
        await settle(pilot)
        type_into(app, "#hero", "Mira")
        type_into(app, "#title", "Drowned Road")
        app.screen.query_one("#premise", TextArea).text = "A caravan vanished."
        await pilot.click("#start")
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        assert app.screen.game_id == server.games[0].id
    (request,) = server.created
    assert (request.pack_id, request.archetype_id, request.hero_name, request.premise) == (
        "base",
        "scout",
        "Mira",
        "A caravan vanished.",
    )


async def test_archive_needs_confirmation(tmp_path: Path) -> None:
    server = FakeServer(games=[a_game("One"), a_game("Two")])
    app = await logged_in_app(tmp_path, server)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        await pilot.press("a")
        await pilot.press("n")  # not confirmed
        await settle(pilot)
        assert len(server.games) == 2
        await pilot.press("a")
        await pilot.press("y")
        await settle(pilot)
        assert [g.title for g in server.games] == ["Two"]
        assert app.screen.query_one("#games", OptionList).option_count == 1


async def test_logout_forgets_token(tmp_path: Path) -> None:
    server = FakeServer()
    app = await logged_in_app(tmp_path, server)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        await pilot.press("l")
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
    saved = app.services.store.load()
    assert saved is not None and saved.token is None
    assert server.calls == ["logout"]


async def test_unreachable_server_shows_why(tmp_path: Path) -> None:

    services = fake_services(tmp_path, FakeServer())
    services = type(services)(
        store=services.store,
        api_factory=services.api_factory,
        connection_factory=services.connection_factory,
        check_server=lambda url: ServerCheck(False, f"Cannot reach a TaleWeaver server at {url}"),
    )
    app = TaleWeaverApp(services)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        type_into(app, "#server", "nowhere.example")
        await pilot.click("#connect")
        await settle(pilot)
        assert isinstance(app.screen, ConnectScreen)
        assert "Cannot reach" in text_of(app, "#error")


async def test_a_server_down_at_start_keeps_the_login(tmp_path: Path) -> None:
    server = FakeServer(games=[a_game()])
    token = server.issue("mira").token
    server.me_failures.append(ApiError(None, "unreachable", "Cannot reach https://tw.example."))
    services = fake_services(
        tmp_path, server, Credentials(server_url=SERVER, username="mira", token=token)
    )
    app = TaleWeaverApp(services)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        assert isinstance(app.screen, ConnectScreen)
        assert "Cannot reach" in text_of(app, "#error")
        await pilot.click("#connect")
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)
    saved = services.store.load()
    assert saved is not None and saved.token == token


async def test_a_401_on_the_games_screen_goes_to_login(tmp_path: Path) -> None:
    server = FakeServer()
    app = await logged_in_app(tmp_path, server)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        server.tokens.clear()  # revoked on the server
        await pilot.press("n")
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        assert "Please log in again." in text_of(app, "#error")
    saved = app.services.store.load()
    assert saved is not None and saved.token is None


async def test_an_overlong_password_is_a_message_not_a_crash(tmp_path: Path) -> None:
    app = TaleWeaverApp(fake_services(tmp_path, FakeServer(), Credentials(server_url=SERVER)))
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        type_into(app, "#username", "mira")
        type_into(app, "#password", "SECRET" * 50)
        await pilot.click("#login")
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        message = text_of(app, "#error")
        assert message and "SECRET" not in message


async def test_wizard_lists_the_default_pack_first(tmp_path: Path) -> None:
    server = FakeServer()
    server.pack_list = [
        PackInfo(pack_id="base", name="Base World", description="", builtin=True, revision=1),
        PackInfo(
            pack_id="sea",
            name="Salt Sea",
            description="Islands",
            builtin=False,
            revision=2,
            default=True,
        ),
    ]
    app = await logged_in_app(tmp_path, server)
    async with app.run_test(size=(100, 40)) as pilot:
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        packs = app.screen.query_one("#packs", OptionList)
        first = str(packs.get_option_at_index(0).prompt)
        assert "Salt Sea" in first and "default" in first
        assert "Base World" in str(packs.get_option_at_index(1).prompt)
        assert packs.highlighted == 0
        await pilot.press("enter")
        await settle(pilot)
        app.screen.query_one("#archetypes", OptionList).highlighted = 0
        app.screen.query_one("#archetypes", OptionList).focus()
        await pilot.press("enter")
        await settle(pilot)
        type_into(app, "#hero", "Mira")
        await pilot.click("#start")
        await settle(pilot)
    assert server.created[0].pack_id == "sea"
