import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from client_fakes import FakeConnection, FakeServer, a_game, fake_services, scripted_factory
from taleweaver_client.config import Credentials
from taleweaver_client.connection import ConnectionLostError, reason_for
from taleweaver_client.ui.app import TaleWeaverApp
from taleweaver_client.ui.camp import CampScreen
from taleweaver_client.ui.fight import FightScreen
from taleweaver_client.ui.games import GamesScreen
from taleweaver_client.ui.gear import GearScreen
from taleweaver_client.ui.levelup import LevelUpScreen
from taleweaver_client.ui.login import LoginScreen
from taleweaver_client.ui.loot import LootScreen
from taleweaver_client.ui.play import PlayScreen
from taleweaver_client.ui.shop import ShopScreen
from taleweaver_protocol import (
    Action,
    CampMember,
    CampView,
    Command,
    ErrorMessage,
    FightChoice,
    FightCombatant,
    FightView,
    GearLine,
    GearView,
    LevelUpView,
    LootItem,
    LootView,
    NarrationChunk,
    Panel,
    ScreenIntent,
    ScreenState,
    ShopIntent,
    ShopLine,
    ShopView,
    StatusLine,
    StoryBlock,
    TurnDone,
    WornLine,
)
from textual.events import Key
from textual.pilot import Pilot
from textual.widgets import Input, RichLog, Static

SERVER = "https://tw.example"


async def settle(pilot: Pilot[None]) -> None:
    for _ in range(3):
        await pilot.pause()


def story(app: TaleWeaverApp) -> str:
    return "\n".join(line.text for line in app.screen.query_one("#story", RichLog).lines)


async def play(tmp_path: Path, attempts: list[object]) -> tuple[TaleWeaverApp, object]:
    server = FakeServer()
    game = a_game()
    server.games.append(game)
    token = server.issue("mira").token
    factory = scripted_factory(game, attempts)
    services = replace(
        fake_services(
            tmp_path, server, Credentials(server_url=SERVER, username="mira", token=token)
        ),
        connection_factory=factory,
    )
    return TaleWeaverApp(services), (game, factory)


async def open_play(app: TaleWeaverApp, pilot: Pilot[None], game_id: object) -> None:
    await settle(pilot)
    await app.push_screen(PlayScreen(game_id, "Drowned Road", backoff=[0, 0, 0]))  # type: ignore[arg-type]
    await settle(pilot)


async def submit(app: TaleWeaverApp, pilot: Pilot[None], text: str) -> None:
    app.screen.query_one("#input", Input).value = text
    app.screen.query_one("#input", Input).focus()
    await pilot.press("enter")
    await settle(pilot)


async def test_welcome_story_turn_done_and_numbered_suggestion(tmp_path: Path) -> None:
    conn = FakeConnection(
        [
            StoryBlock(seq=1, kind="narration", text="Rain on the river."),
            TurnDone(suggestions=["Take the marsh road", "Ask about Haske"]),
        ]
    )
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        shown = story(app)
        assert "Rain on the river." in shown
        assert "1) Take the marsh road" in shown and "2) Ask about Haske" in shown
        assert "Mira" in str(app.screen.query_one("#status", Static).render())
        await submit(app, pilot, "1")
    assert conn.sent == [Action(text="Take the marsh road")]


async def test_panel_shows_and_tab_toggles(tmp_path: Path) -> None:
    conn = FakeConnection([Panel(panel="party", title="Party", rows=[("Mira L1", "HP 44/44")])])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        panel = app.screen.query_one("#panel", Static)
        assert panel.display and "HP 44/44" in str(panel.render())
        await pilot.press("tab")
        await settle(pilot)
        assert not panel.display
        await pilot.press("tab")
        await settle(pilot)
        assert panel.display


async def test_lost_connection_reconnects(tmp_path: Path) -> None:
    first = FakeConnection(
        [StoryBlock(seq=1, kind="narration", text="Before."), ConnectionLostError(reason_for(None))]
    )
    second = FakeConnection([StoryBlock(seq=2, kind="narration", text="Back again.")])
    app, (game, factory) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await settle(pilot)
        shown = story(app)
        assert "Connection lost." in shown and "Reconnected." in shown and "Back again." in shown
    assert len(factory.opened) == 2


async def test_replaced_connection_does_not_retry(tmp_path: Path) -> None:
    first = FakeConnection([ConnectionLostError(reason_for(4001))])
    app, (game, factory) = await play(tmp_path, [first])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert "opened somewhere else" in story(app)
        assert len(factory.opened) == 1
        await pilot.press("space")
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)


async def test_quit_returns_to_games(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "/q")
        assert isinstance(app.screen, GamesScreen)
    assert conn.closed


async def test_empty_input_sends_nothing(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "   ")
        await submit(app, pilot, "/party")
    assert len(conn.sent) == 1


async def test_story_rewraps_when_the_panel_opens(tmp_path: Path) -> None:
    long = "word " * 40
    conn = FakeConnection(
        [
            StoryBlock(seq=1, kind="narration", text=long.strip()),
            Panel(panel="party", title="Party", rows=[("Mira L1", "HP 44/44")]),
        ]
    )
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        log = app.screen.query_one("#story", RichLog)
        widest = max(line.cell_length for line in log.lines)
        assert widest <= log.scrollable_content_region.width


async def test_an_overlong_paste_is_a_message_not_a_crash(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "x" * 2001)
        assert isinstance(app.screen, PlayScreen)
        assert "too long" in story(app)
    assert conn.sent == []


async def test_backoff_starts_over_after_each_successful_reconnect(tmp_path: Path) -> None:
    lost = ConnectionLostError(reason_for(None))
    attempts: list[object] = [
        FakeConnection([lost]),
        FakeConnection([lost]),
        FakeConnection([lost]),
        FakeConnection([]),
    ]
    app, (game, _) = await play(tmp_path, attempts)
    waited: list[float] = []

    async def no_wait(seconds: float) -> None:
        waited.append(seconds)

    async with app.run_test(size=(100, 30)) as pilot:
        await settle(pilot)
        await app.push_screen(PlayScreen(game.id, "Drowned Road", backoff=[5, 6, 7], sleep=no_wait))
        await settle(pilot)
        await settle(pilot)
    assert waited == [5, 5, 5]


async def test_two_keys_after_the_end_return_to_games_once(tmp_path: Path) -> None:
    app, (game, _) = await play(tmp_path, [FakeConnection([ConnectionLostError(reason_for(4004))])])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        app.screen.post_message(Key("a", "a"))
        app.screen.post_message(Key("b", "b"))
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)


async def test_logged_out_mid_game_goes_to_login(tmp_path: Path) -> None:
    app, (game, _) = await play(tmp_path, [FakeConnection([ConnectionLostError(reason_for(4003))])])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("space")
        await settle(pilot)
        assert isinstance(app.screen, LoginScreen)
        assert "Please log in again." in str(app.screen.query_one("#error", Static).render())


async def test_reconnect_sends_last_seq_and_skips_duplicates(tmp_path: Path) -> None:
    first = FakeConnection(
        [
            StoryBlock(seq=1, kind="narration", text="One."),
            StoryBlock(seq=2, kind="narration", text="Two."),
            ConnectionLostError(reason_for(None)),
        ]
    )
    second = FakeConnection(
        [
            StoryBlock(seq=2, kind="narration", text="Two."),  # a duplicate the server re-sent
            StoryBlock(seq=3, kind="narration", text="Three."),
        ]
    )
    app, (game, factory) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await settle(pilot)
        shown = story(app)
    assert factory.after_seqs == [0, 2]
    assert shown.count("Two.") == 1 and "Three." in shown


def live(app: TaleWeaverApp) -> str:
    widget = app.screen.query_one("#live", Static)
    return str(widget.render()) if widget.display else ""


def status(app: TaleWeaverApp) -> str:
    return str(app.screen.query_one("#status", Static).render())


async def test_live_narration_then_committed_blocks(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "look")
        assert "▸ look" in live(app) and "thinking" in status(app)
        conn.queue.put_nowait(NarrationChunk(text="Rain "))
        conn.queue.put_nowait(NarrationChunk(text="falls"))
        await settle(pilot)
        assert "Rain falls" in live(app)
        conn.queue.put_nowait(StoryBlock(seq=1, kind="player", text="look"))
        conn.queue.put_nowait(StoryBlock(seq=2, kind="narration", text="Rain falls."))
        conn.queue.put_nowait(TurnDone(suggestions=[]))
        await settle(pilot)
        assert live(app) == "" and "Rain falls." in story(app)
        assert "thinking" not in status(app)


async def test_second_action_while_busy_is_held(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "look")
        await submit(app, pilot, "look again")
        await submit(app, pilot, "/party")
        assert "Wait for the game master to finish." in story(app)
    assert [type(m).__name__ for m in conn.sent] == ["Action", "Command"]


async def test_error_clears_live_text_and_busy(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "look")
        conn.queue.put_nowait(NarrationChunk(text="Rain "))
        conn.queue.put_nowait(
            ErrorMessage(
                code="gm_unavailable", message="The GM can't be reached — try again shortly."
            )
        )
        await settle(pilot)
        assert live(app) == "" and "try again shortly" in story(app)
        await submit(app, pilot, "look")
    assert conn.sent == [Action(text="look"), Action(text="look")]


async def test_reconnect_clears_live_text(tmp_path: Path) -> None:
    first = FakeConnection([])
    second = FakeConnection([])
    app, (game, _) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "look")
        first.queue.put_nowait(NarrationChunk(text="Rain "))
        await settle(pilot)
        assert "Rain" in live(app)
        first.queue.put_nowait(ConnectionLostError(reason_for(None)))
        await settle(pilot)
        await settle(pilot)
        assert "Reconnected." in story(app) and live(app) == ""
        await submit(app, pilot, "look")  # no longer busy: the backlog brings the turn
    assert second.sent == [Action(text="look")]


def status_line(**over: object) -> StatusLine:
    base = dict(
        hero="Mira",
        level=1,
        hp=44,
        max_hp=44,
        mp=11,
        max_mp=11,
        coins=50,
        currency="gold",
        day=1,
        hour=8,
        place="Wendt",
    )
    return StatusLine.model_validate(base | over)


async def test_status_bar_follows_status_lines(tmp_path: Path) -> None:
    conn = FakeConnection([status_line(), status_line(hp=30)])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert "HP 30/44" in status(app) and "Wendt" in status(app)
        await submit(app, pilot, "look")
        assert "thinking" in status(app) and "HP 30/44" in status(app)
        conn.queue.put_nowait(TurnDone(suggestions=[]))
        await settle(pilot)
        assert "thinking" not in status(app) and "HP 30/44" in status(app)


async def test_help_panel_gets_the_local_commands(tmp_path: Path) -> None:
    conn = FakeConnection([Panel(panel="help", title="Commands", rows=[("/party", "your party")])])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        shown = str(app.screen.query_one("#panel").render())
    assert "/party" in shown and "/quit" in shown and "/clear" in shown


async def test_clear_empties_the_story_view(tmp_path: Path) -> None:
    conn = FakeConnection([StoryBlock(seq=1, kind="narration", text="Rain on the river.")])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert "Rain on the river." in story(app)
        await submit(app, pilot, "/clear")
        assert "Rain on the river." not in story(app)
    assert conn.sent == []  # the client's own command: nothing goes to the server


async def test_suggestions_are_cleared_once_acted_on(tmp_path: Path) -> None:
    conn = FakeConnection([TurnDone(suggestions=["Take the marsh road"])])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "1")
        conn.queue.put_nowait(TurnDone(suggestions=[]))  # the turn ends with no new moves
        await settle(pilot)
        await submit(app, pilot, "1")
    assert conn.sent == [Action(text="Take the marsh road"), Action(text="1")]


async def test_a_suggestion_picked_while_busy_is_held(tmp_path: Path) -> None:
    conn = FakeConnection([TurnDone(suggestions=["Take the marsh road", "Wait"])])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await submit(app, pilot, "look")
        await submit(app, pilot, "2")
        assert "Wait for the game master to finish." in story(app)
    assert conn.sent == [Action(text="look")]


def panel_text(app: TaleWeaverApp) -> str:
    return str(app.screen.query_one("#panel").render())


def commands_sent(conn: FakeConnection) -> list[str]:
    from taleweaver_protocol import Command

    return [m.name for m in conn.sent if isinstance(m, Command)]


async def test_alt_numbers_open_and_fetch_tabs(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("alt+6")
        await settle(pilot)
        assert commands_sent(conn) == ["journal"]
        conn.queue.put_nowait(
            Panel(panel="journal", title="Journal", rows=[("Find the Wagons", "")])
        )
        await settle(pilot)
        shown = panel_text(app)
        assert app.screen.query_one("#panel").display and "Find the Wagons" in shown
        assert "6 Journal" in shown


async def test_arrows_switch_tabs_only_with_an_empty_input(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("alt+1")
        await settle(pilot)
        await pilot.press("right")
        await settle(pilot)
        assert commands_sent(conn) == ["stats", "skills"]
        app.screen.query_one("#input", Input).value = "go n"
        await pilot.press("left")
        await settle(pilot)
        assert commands_sent(conn) == ["stats", "skills"]  # it moved the cursor instead


async def test_open_tab_refreshes_after_a_turn_without_popping_up(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        conn.queue.put_nowait(TurnDone(suggestions=[]))
        await settle(pilot)
        assert commands_sent(conn) == []  # the side panel is closed: nothing to refresh
        await pilot.press("alt+5")
        await settle(pilot)
        await pilot.press("tab")  # close it again…
        await settle(pilot)
        await pilot.press("tab")  # …and open: still on Inventory
        await settle(pilot)
        conn.queue.put_nowait(TurnDone(suggestions=[]))
        await settle(pilot)
        assert commands_sent(conn)[-1] == "inventory"
        await pilot.press("tab")
        await settle(pilot)
        conn.queue.put_nowait(Panel(panel="inventory", title="Inventory", rows=[("Potion", "2")]))
        await settle(pilot)
        assert not app.screen.query_one("#panel").display  # a quiet refresh never pops it open


async def test_look_shows_as_a_view_and_tabs_come_back(tmp_path: Path) -> None:
    conn = FakeConnection([Panel(panel="look", title="Potion", rows=[("Price", "8")])])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert "Potion" in panel_text(app) and "Price" in panel_text(app)
        await pilot.press("alt+2")
        await settle(pilot)
        assert "2 Skills" in panel_text(app) and "Price" not in panel_text(app)


async def test_narrow_terminal_panel_takes_at_most_half(tmp_path: Path) -> None:
    conn = FakeConnection([Panel(panel="stats", title="Mira L1", rows=[("Might", "4")])])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(60, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert app.screen.query_one("#panel").size.width <= 30


async def press_raw(app: TaleWeaverApp, pilot: Pilot[None], raw: str) -> None:
    """Feed what a real terminal sends through Textual's own parser, as its driver does."""
    from textual._xterm_parser import XTermParser

    for event in XTermParser(debug=False).feed(raw):
        app.post_message(event)
    await settle(pilot)


async def test_legacy_alt_digits_open_tabs(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await press_raw(app, pilot, "\x1b6")  # Alt+6 in xterm, VTE and Windows Terminal
        assert app.screen.query_one("#input", Input).value == ""  # not "§"
        await press_raw(app, pilot, "\x1b1")
    assert commands_sent(conn) == ["journal", "stats"]


class SlowClose(FakeConnection):
    def __init__(self, script: list[object]) -> None:
        super().__init__(script)
        self.release = asyncio.Event()

    async def close(self) -> None:
        await self.release.wait()
        self.closed = True


async def test_a_refresh_never_cancels_leaving(tmp_path: Path) -> None:
    conn = SlowClose([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("alt+1")
        await settle(pilot)
        await submit(app, pilot, "/q")  # waiting for the socket to close…
        conn.queue.put_nowait(TurnDone(suggestions=[]))  # …a turn ends: the tab refreshes
        await settle(pilot)
        conn.release.set()
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)


async def test_a_stale_quiet_tag_never_swallows_the_players_command(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("alt+2")
        await settle(pilot)
        conn.queue.put_nowait(TurnDone(suggestions=[]))  # quiet refresh of Skills…
        conn.queue.put_nowait(ErrorMessage(code="command_failed", message="That didn't work."))
        await settle(pilot)
        await pilot.press("tab")  # close the panel
        await settle(pilot)
        await submit(app, pilot, "/skills")  # the player asks for it
        conn.queue.put_nowait(Panel(panel="skills", title="Mira L1", rows=[("Melee", "2")]))
        await settle(pilot)
        assert app.screen.query_one("#panel").display


async def test_reopening_with_tab_refetches_the_tab(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("alt+1")
        await settle(pilot)
        conn.queue.put_nowait(Panel(panel="stats", title="Mira L1", rows=[("Might", "4")]))
        await settle(pilot)
        await pilot.press("tab")
        await settle(pilot)
        await pilot.press("tab")
        await settle(pilot)
        assert commands_sent(conn) == ["stats", "stats"]
        assert "Might" in panel_text(app)  # the kept content shows meanwhile


@pytest.mark.parametrize("key", ["left", "right", "tab"])
async def test_keys_after_the_end_return_to_games(tmp_path: Path, key: str) -> None:
    conn = FakeConnection([ConnectionLostError(reason_for(4004))])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(120, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press(key)
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)


# --- fights -------------------------------------------------------------------------


def fight_state(step: int = 0, *, outcome: str = "", log: list[str] | None = None) -> ScreenState:
    hero = FightCombatant(
        id="hero",
        name="Mira",
        side="party",
        hp=40,
        max_hp=44,
        mp=11,
        max_mp=11,
        alive=True,
        boss=False,
        statuses=[],
    )
    wolf = FightCombatant(
        id="wolf#1",
        name="Wolf",
        side="enemy",
        hp=0 if outcome else 9,
        max_hp=9,
        mp=0,
        max_mp=0,
        alive=not outcome,
        boss=False,
        statuses=[],
    )
    choices = (
        []
        if outcome
        else [FightChoice(index=0, label="Attack Wolf"), FightChoice(index=1, label="Defend")]
    )
    view = FightView(
        actor="" if outcome else "Mira",
        combatants=[hero, wolf],
        next_up=["Mira", "Wolf"],
        turn_order=["hero", "wolf#1"],
        choices=choices,
        log=log if log is not None else [f"step {step}"],
        outcome=outcome,
        rating="easy",
        step=step,  # type: ignore[arg-type]
    )
    return ScreenState(screen="fight", view=view)


LOOT = ScreenState(
    screen="loot",
    view=LootView(
        items=[LootItem(name="Potion", count=1, rows=[("Price", "8")])], coins=5, currency="gold"
    ),
)
STATUS = StatusLine(
    hero="Mira",
    level=1,
    hp=40,
    max_hp=44,
    mp=11,
    max_mp=11,
    coins=55,
    currency="gold",
    day=1,
    hour=8,
    place="",
)


def play_screen(app: TaleWeaverApp) -> PlayScreen:
    return next(s for s in app.screen_stack if isinstance(s, PlayScreen))


def play_story(app: TaleWeaverApp) -> str:
    return "\n".join(line.text for line in play_screen(app).query_one("#story", RichLog).lines)


async def test_a_fight_screen_opens_updates_and_sends_intents(tmp_path: Path) -> None:
    conn = FakeConnection([TurnDone(), fight_state(0)])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        fight = app.screen
        assert isinstance(fight, FightScreen)
        await pilot.press("enter")
        await settle(pilot)
        assert conn.sent[-1] == ScreenIntent(screen="fight", choice=0, step=0)
        conn.queue.put_nowait(fight_state(2))
        await settle(pilot)
        assert app.screen is fight and fight.query_one("#log", RichLog).lines


async def test_victory_then_loot_then_the_story(tmp_path: Path) -> None:
    conn = FakeConnection(
        [
            fight_state(4, outcome="victory"),
            LOOT,
            NarrationChunk(text="The wolf "),
            StoryBlock(seq=7, kind="narration", text="The wolf lies still."),
            TurnDone(suggestions=["Skin it"]),
            STATUS,
        ]
    )
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert isinstance(app.screen, FightScreen)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, LootScreen)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        shown = play_story(app)
    assert "The wolf lies still." in shown and "1) Skin it" in shown


async def test_a_defeat_opens_no_loot(tmp_path: Path) -> None:
    conn = FakeConnection([fight_state(4, outcome="defeat"), TurnDone()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)


async def test_bad_intent_shows_on_the_fight_screen(tmp_path: Path) -> None:
    conn = FakeConnection([fight_state(0)])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        fight = app.screen
        assert isinstance(fight, FightScreen)
        await pilot.press("enter")
        await settle(pilot)
        conn.queue.put_nowait(
            ErrorMessage(code="bad_intent", message="That screen is out of date.")
        )
        await settle(pilot)
        assert "out of date" in str(fight.query_one("#notice", Static).render())
        await pilot.press("2")
        await settle(pilot)
    assert [m for m in conn.sent if isinstance(m, ScreenIntent)] == [
        ScreenIntent(screen="fight", choice=0, step=0),
        ScreenIntent(screen="fight", choice=1, step=0),
    ]


async def test_reconnect_mid_fight_updates_the_open_screen(tmp_path: Path) -> None:
    first = FakeConnection([fight_state(0, log=["a"]), ConnectionLostError(reason_for(None))])
    second = FakeConnection([fight_state(1, log=["b"]), STATUS])
    app, (game, _) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await settle(pilot)
        fight = app.screen
        assert isinstance(fight, FightScreen)
        assert len(fight.query_one("#log", RichLog).lines) == 2  # the old line kept


async def test_reconnect_after_the_fight_ended_says_so(tmp_path: Path) -> None:
    first = FakeConnection([fight_state(0)])
    second = FakeConnection([STATUS])
    app, (game, _) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        fight = app.screen
        assert isinstance(fight, FightScreen)
        first.queue.put_nowait(ConnectionLostError(reason_for(None)))  # it ends meanwhile
        await settle(pilot)
        assert app.screen is fight
        shown = str(fight.query_one("#tabs", Static).render())
        assert "The fight is over." in shown and "Enter: continue" in shown
        await pilot.press("2")  # no picks on an ended fight
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        told = play_story(app)
    assert told.rstrip().endswith("The fight is over.")
    assert not [m for m in first.sent + second.sent if isinstance(m, ScreenIntent)]


async def test_a_connection_ended_for_good_mid_fight_lets_the_player_out(tmp_path: Path) -> None:
    conn = FakeConnection([fight_state(0)])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        fight = app.screen
        assert isinstance(fight, FightScreen)
        conn.queue.put_nowait(ConnectionLostError(reason_for(4001)))  # opened elsewhere
        await settle(pilot)
        shown = str(fight.query_one("#tabs", Static).render())
        assert reason_for(4001).message in shown and "Enter: continue" in shown
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        await pilot.press("space")  # the play screen's "any key" takes over
        await settle(pilot)
        assert isinstance(app.screen, GamesScreen)
    assert not [m for m in conn.sent if isinstance(m, ScreenIntent)]


async def test_a_status_line_before_the_fight_on_reconnect_keeps_the_fight(tmp_path: Path) -> None:
    first = FakeConnection([fight_state(0)])
    second = FakeConnection([STATUS, fight_state(1)])  # a late status from the old socket
    app, (game, _) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        fight = app.screen
        assert isinstance(fight, FightScreen)
        first.queue.put_nowait(ConnectionLostError(reason_for(None)))
        await settle(pilot)
        assert app.screen is fight
        assert "The fight is over." not in str(fight.query_one("#tabs", Static).render())
        await pilot.press("enter")
        await settle(pilot)
    assert second.sent[-1] == ScreenIntent(screen="fight", choice=0, step=1)


# --- shops --------------------------------------------------------------------------


def shop_state(total: int = 0, done: str = "") -> ScreenState:
    potion = ShopLine(item="potion", name="Potion", price=8, count=3, basket=0, about=[])
    view = ShopView(
        merchant="oda",
        merchant_name="Oda",
        attitude="neutral",
        haggle="",
        can_haggle=True,
        member="hero",
        members=[("hero", "Mira")],
        wares=[potion],
        bag=[],
        buys={},
        sells={},
        total=total,
        coins=50,
        currency="gold",
        problem="The basket is empty.",
        done=done,
    )
    return ScreenState(screen="shop", view=view)


async def test_a_shop_state_opens_and_updates_the_shop_screen(tmp_path: Path) -> None:
    conn = FakeConnection([shop_state()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        shop = app.screen
        assert isinstance(shop, ShopScreen)
        await pilot.press("enter")
        await settle(pilot)
        assert conn.sent[-1] == ShopIntent(
            merchant="oda", action="look", buys={"potion": 1}, member="hero"
        )
        conn.queue.put_nowait(
            StoryBlock(seq=5, kind="change", text="Mira buys Potion from Oda for 8 gold.")
        )
        conn.queue.put_nowait(shop_state(done="Mira buys Potion from Oda for 8 gold."))
        await settle(pilot)
        assert app.screen is shop
        await pilot.press("escape")
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        assert "Mira buys Potion from Oda" in play_story(app)


async def test_bad_intent_shows_on_the_shop_screen(tmp_path: Path) -> None:
    conn = FakeConnection([shop_state()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        shop = app.screen
        assert isinstance(shop, ShopScreen)
        await pilot.press("p")
        await settle(pilot)
        conn.queue.put_nowait(ErrorMessage(code="bad_intent", message="The basket is empty."))
        await settle(pilot)
        assert "basket is empty" in str(shop.query_one("#notice", Static).render())


async def test_no_shop_over_a_fight(tmp_path: Path) -> None:
    conn = FakeConnection([fight_state(0), shop_state()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert isinstance(app.screen, FightScreen)


async def test_a_shop_resyncs_after_a_reconnect(tmp_path: Path) -> None:
    first = FakeConnection([shop_state()])
    second = FakeConnection([STATUS])
    app, (game, _) = await play(tmp_path, [first, second])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        shop = app.screen
        assert isinstance(shop, ShopScreen)
        await pilot.press("enter")  # a look in flight...
        await settle(pilot)
        first.queue.put_nowait(ConnectionLostError(reason_for(None)))  # ...and the line drops
        await settle(pilot)
        assert app.screen is shop
        # The new connection asks again with the basket the server last confirmed.
        assert second.sent[-1] == ShopIntent(merchant="oda", action="look", member="hero")
        second.queue.put_nowait(shop_state())
        await settle(pilot)
        await pilot.press("p")
        await settle(pilot)
    assert second.sent[-1].action == "pay"  # type: ignore[union-attr]


# --- gear ---------------------------------------------------------------------------


def gear_state() -> ScreenState:
    view = GearView(
        member="hero",
        members=[("hero", "Mira")],
        worn=[
            WornLine(
                slot="main_hand",
                label="Main hand",
                item="sword",
                name="Sword",
                about=[],
                compare=[],
            )
        ],
        bag=[
            GearLine(
                item="potion", name="Potion", count=2, action="drink", note="", about=[], compare=[]
            )
        ],
        stats=[],
        hp="30/44",
        mp="11/11",
        done="",
    )
    return ScreenState(screen="gear", view=view)


async def test_a_gear_state_opens_the_gear_screen(tmp_path: Path) -> None:
    conn = FakeConnection([gear_state()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        gear = app.screen
        assert isinstance(gear, GearScreen)
        conn.queue.put_nowait(
            ErrorMessage(code="bad_intent", message="Mira is already at full health")
        )
        await settle(pilot)
        assert "full health" in str(gear.query_one("#notice", Static).render())
        conn.queue.put_nowait(gear_state())
        await settle(pilot)
        assert app.screen is gear


async def test_loot_g_opens_gear(tmp_path: Path) -> None:
    conn = FakeConnection([fight_state(4, outcome="victory"), LOOT])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("enter")  # close the fight screen
        await settle(pilot)
        assert isinstance(app.screen, LootScreen)
        await pilot.press("g")
        await settle(pilot)
    assert Command(name="gear") in conn.sent


async def test_the_gear_tab_fetches_worn(tmp_path: Path) -> None:
    conn = FakeConnection([])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("alt+4")  # the Gear tab
        await settle(pilot)
    names = [m.name for m in conn.sent if isinstance(m, Command)]
    assert "worn" in names and "gear" not in names


# --- level-up and camp --------------------------------------------------------------


def camp_state() -> ScreenState:
    view = CampView(
        members=[
            CampMember(
                id="hero",
                name="Mira",
                level=1,
                hp="44/44",
                mp="11/11",
                xp="0/100",
                points=2,
                down=False,
            )
        ],
        when="Day 1, 08:00",
        place="",
        usable=[],
    )
    return ScreenState(screen="camp", view=view)


async def test_camp_choices_route(tmp_path: Path) -> None:
    for key, wanted in (
        ("g", Command(name="gear", args=["hero"])),
        ("l", Command(name="levelup", args=["hero"])),
    ):
        conn = FakeConnection([camp_state()])
        app, (game, _) = await play(tmp_path, [conn])
        async with app.run_test(size=(100, 30)) as pilot:
            await open_play(app, pilot, game.id)
            assert isinstance(app.screen, CampScreen)
            await pilot.press(key)
            await settle(pilot)
            assert isinstance(app.screen, PlayScreen)
        assert wanted in conn.sent, key
    conn = FakeConnection([camp_state()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        await pilot.press("r")
        await settle(pilot)
        assert Action(text="We make camp and rest.") in conn.sent
        assert "thinking" in status(app)


async def test_a_levelup_state_opens_the_levelup_screen(tmp_path: Path) -> None:
    view = LevelUpView(
        member="hero",
        members=[("hero", "Mira")],
        level=1,
        xp="0/100",
        attribute_points=1,
        skill_points=0,
        ability_picks=0,
        attributes=[],
        skills=[],
        abilities=[],
        raises={},
        ranks={},
        learn=[],
        preview=[],
        problem="",
        done="",
    )
    conn = FakeConnection([ScreenState(screen="levelup", view=view)])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        screen = app.screen
        assert isinstance(screen, LevelUpScreen)
        conn.queue.put_nowait(ErrorMessage(code="bad_intent", message="no attribute points left"))
        await settle(pilot)
        assert "no attribute points" in str(screen.query_one("#notice", Static).render())


async def test_a_screen_closed_while_waiting_stays_closed(tmp_path: Path) -> None:
    conn = FakeConnection([gear_state()])
    app, (game, _) = await play(tmp_path, [conn])
    async with app.run_test(size=(100, 30)) as pilot:
        await open_play(app, pilot, game.id)
        assert isinstance(app.screen, GearScreen)
        await pilot.press("enter", "escape")  # take off the sword... and leave at once
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        conn.queue.put_nowait(gear_state())  # the late answer
        await settle(pilot)
        assert isinstance(app.screen, PlayScreen)
        await submit(app, pilot, "/gear")  # asked for again: it opens
        conn.queue.put_nowait(gear_state())
        await settle(pilot)
        assert isinstance(app.screen, GearScreen)
