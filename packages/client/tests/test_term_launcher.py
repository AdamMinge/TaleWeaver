"""The inline launcher: server, login or invite, your games, a new game."""

from pathlib import Path
from typing import Any

from client_fakes import PASSWORD, FakeServer, a_game, fake_services
from taleweaver_client.api import ApiError
from taleweaver_client.config import Credentials
from taleweaver_client.server_check import ServerCheck
from taleweaver_client.term.launcher import Launcher
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import GameSummary, PackInfo, ScenarioInfo
from term_helpers import ScriptedUi, story_out

SERVER = "https://tw.example"
THEME = Theme(DARK, color=False)


def logged_in(server: FakeServer) -> Credentials:
    return Credentials(server_url=SERVER, username="mira", token=server.issue("mira").token)


async def launch(
    tmp_path: Path, server: FakeServer, ui: ScriptedUi, creds: Credentials | None = None, **kw: Any
) -> tuple[list[GameSummary], str, Any]:
    services = fake_services(tmp_path, server, creds)
    if "check" in kw:
        from dataclasses import replace

        services = replace(services, check_server=kw["check"])
    played: list[GameSummary] = []

    async def play(game: GameSummary) -> None:
        played.append(game)

    out, story = story_out()
    await Launcher(services, ui, out, THEME, play).run()
    return played, story.getvalue(), services.store


async def test_first_run_asks_the_server_then_logs_in(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi("tw.example", ("enter", 0), "mira", PASSWORD)
    _, story, store = await launch(tmp_path, server, ui)
    creds = store.load()
    assert creds.server_url == SERVER and creds.username == "mira" and creds.token
    assert ui.titles()[:4] == ["Server address", "Log in", "Username", "Password"]
    assert ui.asked[-1][1] == "Your games" and ui.asked[-1][2] == ["+ New game"]
    assert "Connected to TaleWeaver" in story and creds.token not in story


async def test_redeem_invite_creates_the_account(tmp_path: Path) -> None:
    server = FakeServer()
    creds = Credentials(server_url=SERVER)
    ui = ScriptedUi(("enter", 1), "INVITE", "odo", "a-long-password")
    _, _, store = await launch(tmp_path, server, ui, creds)
    assert server.passwords["odo"] == "a-long-password" and store.load().username == "odo"


async def test_wrong_password_says_why_and_asks_again(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi(("enter", 0), "mira", "wrong", ("enter", 0), "mira", PASSWORD)
    _, story, store = await launch(tmp_path, server, ui, Credentials(server_url=SERVER))
    assert "wrong username or password" in story and store.load().token
    assert ui.asked[4][2] == ["mira"]  # the username is offered again


async def test_saved_token_goes_straight_to_the_games(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi()
    await launch(tmp_path, server, ui, logged_in(server))
    assert ui.titles() == ["Your games"]


async def test_expired_token_asks_to_log_in_again(tmp_path: Path) -> None:
    server = FakeServer()
    server.me_failures = [ApiError(401, "unauthorized", "not logged in")]
    ui = ScriptedUi()
    _, story, store = await launch(tmp_path, server, ui, logged_in(server))
    assert "Please log in again." in story and store.load().token is None
    assert ui.titles() == ["Log in"]


async def test_enter_on_a_game_plays_it_then_returns_to_the_list(tmp_path: Path) -> None:
    server = FakeServer()
    game = a_game()
    server.games = [game]
    ui = ScriptedUi(("enter", 0))
    played, _, _ = await launch(tmp_path, server, ui, logged_in(server))
    assert played == [game]
    assert ui.titles() == ["Your games", "Your games"]
    assert ui.asked[0][2][0].startswith("Drowned Road — ") and ui.asked[0][2][-1] == "+ New game"


async def test_archive_needs_confirmation(tmp_path: Path) -> None:
    server = FakeServer()
    server.games = [a_game()]
    ui = ScriptedUi(("a", 0), False, ("a", 0), True)
    played, _, _ = await launch(tmp_path, server, ui, logged_in(server))
    assert server.games == [] and played == []
    assert [k for k, _, _ in ui.asked] == ["choose", "confirm", "choose", "confirm", "choose"]


async def test_logout_forgets_the_token(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi(("l", 0))
    _, _, store = await launch(tmp_path, server, ui, logged_in(server))
    assert store.load().token is None and "logout" in server.calls
    assert ui.titles() == ["Your games", "Log in"]


async def test_new_game_lists_the_default_pack_first_and_starts_it(tmp_path: Path) -> None:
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
    ui = ScriptedUi(
        ("enter", 0), ("enter", 0), ("enter", 1), "Mira", "Drowned Road", "A caravan.", "defaults"
    )
    played, _, _ = await launch(tmp_path, server, ui, logged_in(server))
    packs = ui.asked[1][2]
    assert packs[0].startswith("Salt Sea") and "(default)" in packs[0] and "Base" in packs[1]
    (request,) = server.created
    assert (request.pack_id, request.hero_name, request.title, request.premise) == (
        "sea",
        "Mira",
        "Drowned Road",
        "A caravan.",
    )
    assert request.archetype_id == "scout" and [g.title for g in played] == ["Drowned Road"]


async def test_escape_in_the_wizard_goes_back_one_step(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi(("enter", 0), ("enter", 0), None, None)  # pack, then Esc at class, then Esc
    await launch(tmp_path, server, ui, logged_in(server))
    assert ui.titles() == ["Your games", "Pack", "Class", "Pack", "Your games"]


async def test_unreachable_server_shows_why(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi("tw.example")
    _, story, store = await launch(
        tmp_path, server, ui, check=lambda url: ServerCheck(False, "Can't reach tw.example.")
    )
    assert "Can't reach tw.example." in story and store.load() is None
    assert ui.titles() == ["Server address", "Server address"]


UNREACHABLE = ApiError(None, "unreachable", "Cannot reach the server right now.")


async def test_api_failures_in_the_wizard_and_archive_say_why_and_carry_on(tmp_path: Path) -> None:
    server = FakeServer()
    server.games = [a_game()]
    server.failures = {"packs": UNREACHABLE}
    ui = ScriptedUi(("enter", 1), ("a", 0), True)
    _, story, _ = await launch(tmp_path, server, ui, logged_in(server))
    assert story.count("Cannot reach the server right now.") == 1
    assert server.games == []  # the first run archived it once the server was back
    server.games = [a_game()]
    server.failures = {"archive_game": UNREACHABLE, "archetypes": UNREACHABLE}
    ui = ScriptedUi(("a", 0), True, ("enter", 1), ("enter", 0))
    _, story, _ = await launch(tmp_path, server, ui, logged_in(server))
    assert story.count("Cannot reach the server right now.") == 2
    assert server.games  # not archived


async def test_losing_the_server_on_the_list_offers_to_try_again(tmp_path: Path) -> None:
    server = FakeServer()
    server.games = [a_game()]
    ui = ScriptedUi(("enter", 0), ("enter", 0))  # play, then "Try again", then quit
    played: list[str] = []

    async def play(game: GameSummary) -> None:
        played.append(game.title)
        server.failures = {"games": UNREACHABLE}  # the server goes away while playing

    out, buffer = story_out()
    await Launcher(fake_services(tmp_path, server, logged_in(server)), ui, out, THEME, play).run()
    assert "Cannot reach the server right now." in buffer.getvalue()
    assert ui.titles() == ["Your games", "Can't reach the server", "Your games"]


async def test_t_on_the_games_list_toggles_and_saves_the_theme(tmp_path: Path) -> None:
    from taleweaver_client.config import SettingsStore
    from taleweaver_client.term.theme import LIGHT

    server = FakeServer()
    settings = SettingsStore(tmp_path / "settings.json")
    ui = ScriptedUi(("t", 0))
    out, story = story_out()
    launcher = Launcher(
        fake_services(tmp_path, server, logged_in(server)),
        ui,
        out,
        THEME,
        lambda g: None,  # type: ignore[arg-type,return-value]
        settings=settings,
    )
    await launcher.run()
    assert launcher.theme.palette == LIGHT and settings.load().theme == "light"
    assert "Light colours." in story.getvalue()


async def test_login_only_switches_the_server_and_logs_in(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi(("enter", 0), "mira", PASSWORD)
    services = fake_services(tmp_path, server, Credentials(server_url="https://old.example"))
    out, _ = story_out()
    done = await Launcher(services, ui, out, THEME, lambda g: None).login("tw.example")  # type: ignore[arg-type,return-value]
    creds = services.store.load()
    assert done and creds.server_url == SERVER and creds.token  # type: ignore[union-attr]
    assert ui.titles() == ["Log in", "Username", "Password"]


async def test_login_without_a_server_logs_in_again_and_revokes_the_old_token(
    tmp_path: Path,
) -> None:
    server = FakeServer()
    old = logged_in(server)
    ui = ScriptedUi(("enter", 0), "mira", PASSWORD)
    services = fake_services(tmp_path, server, old)
    out, _ = story_out()
    done = await Launcher(services, ui, out, THEME, lambda g: None).login(None)  # type: ignore[arg-type,return-value]
    creds = services.store.load()
    assert done and creds.token and creds.token != old.token  # type: ignore[union-attr]
    assert old.token not in server.tokens  # the old one is revoked, not just forgotten
    assert ui.titles() == ["Log in", "Username", "Password"]


async def test_switching_server_revokes_the_old_token(tmp_path: Path) -> None:
    server = FakeServer()
    old = Credentials(
        server_url="https://old.example", username="mira", token=server.issue("mira").token
    )
    ui = ScriptedUi(("enter", 0), "mira", PASSWORD)
    services = fake_services(tmp_path, server, old)
    out, _ = story_out()
    await Launcher(services, ui, out, THEME, lambda g: None).login("tw.example")  # type: ignore[arg-type,return-value]
    assert old.token not in server.tokens


async def test_the_server_is_saved_where_it_really_answered(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi("http://tw.example")
    check = lambda url: ServerCheck(True, "Connected.", url="https://tw.example")  # noqa: E731
    _, _, store = await launch(tmp_path, server, ui, check=check)
    assert store.load().server_url == "https://tw.example"


async def test_new_game_sends_the_chosen_options(tmp_path: Path) -> None:
    from taleweaver_protocol import GameOptionsInfo

    server = FakeServer()
    chosen = GameOptionsInfo(
        narration_language="Polski", suggestions=False, rolls="few", permadeath=True
    )
    ui = ScriptedUi(("enter", 0), ("enter", 0), ("enter", 0), "Mira", "", "", chosen)
    await launch(tmp_path, server, ui, logged_in(server))
    (request,) = server.created
    assert request.options == chosen
    assert ui.titles()[-2] == "Options"


async def test_escape_on_the_options_starts_nothing(tmp_path: Path) -> None:
    server = FakeServer()
    ui = ScriptedUi(("enter", 0), ("enter", 0), ("enter", 0), "Mira", "", "", None)
    await launch(tmp_path, server, ui, logged_in(server))
    assert server.created == []


# --- test mode ---------------------------------------------------------------------------

SCENARIOS = [
    ScenarioInfo(
        id="fight_two_wolves", title="Fight · two wolves", summary="a soldier", opens="fight"
    ),
    ScenarioInfo(
        id="shop_haggle", title="Shop · haggle and pay", summary="120 coins", opens="shop"
    ),
]


async def sandbox(tmp_path: Path, server: FakeServer, ui: ScriptedUi) -> tuple[list[Any], str, Any]:
    services = fake_services(tmp_path, server, logged_in(server))
    played: list[tuple[GameSummary, str]] = []

    async def play(game: GameSummary, command: str = "") -> None:
        played.append((game, command))

    out, story = story_out()
    launcher = Launcher(services, ui, out, THEME, play, sandbox=True)
    await launcher.run()
    return played, story.getvalue(), launcher


async def test_sandbox_lists_scenarios_and_plays_the_chosen_one(tmp_path: Path) -> None:
    server = FakeServer(admins={"mira"}, scenarios=SCENARIOS)
    ui = ScriptedUi(("enter", 1), ("enter", 0), None)  # the shop, then the wolves, then Esc
    played, _, launcher = await sandbox(tmp_path, server, ui)
    assert server.started == ["shop_haggle", "fight_two_wolves"]
    assert [(g.title, g.sandbox, c) for g, c in played] == [
        ("Shop · haggle and pay", True, "/shop x"),
        ("Fight · two wolves", True, ""),
    ]
    assert ui.titles() == ["Test scenarios"] * 3
    assert ui.asked[0][2][1].startswith("Shop · haggle and pay") and not launcher.failed


async def test_sandbox_as_a_player_says_admins_only(tmp_path: Path) -> None:
    server = FakeServer(scenarios=SCENARIOS)
    played, story, launcher = await sandbox(tmp_path, server, ScriptedUi())
    assert "Test mode is for admins." in story and played == [] and launcher.failed


async def test_sandbox_on_an_old_server(tmp_path: Path) -> None:
    server = FakeServer(admins={"mira"})
    played, story, launcher = await sandbox(tmp_path, server, ScriptedUi())
    assert "This server has no test mode; update it." in story and played == [] and launcher.failed
