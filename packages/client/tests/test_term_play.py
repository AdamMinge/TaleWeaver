"""Inline play: the story, live narration, sending, resync and the ends of a session."""

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

from client_fakes import FakeConnection, FakeServer, a_game, fake_services, scripted_factory
from taleweaver_client.config import Credentials
from taleweaver_client.connection import ConnectionLostError, OpenRefusedError, reason_for
from taleweaver_client.term.io import TermIO
from taleweaver_client.term.play import PlaySession
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import (
    Action,
    Command,
    ErrorMessage,
    LootView,
    NarrationChunk,
    Panel,
    ScreenState,
    StatusLine,
    StoryBlock,
    TurnDone,
)
from term_helpers import FakePrompt, FakeScreens, story_out, until

THEME = Theme(DARK, color=False)
STATUS = StatusLine(
    hero="Mira",
    level=1,
    hp=30,
    max_hp=40,
    mp=5,
    max_mp=10,
    coins=3,
    currency="gold",
    day=1,
    hour=9,
    place="Wendt",
)


def block(seq: int, kind: str, text: str, turn: int | None = 1, **kw: Any) -> StoryBlock:
    return StoryBlock(seq=seq, kind=kind, text=text, turn=turn, **kw)  # type: ignore[arg-type]


class Table:
    def __init__(self, tmp_path: Path, attempts: list[object]) -> None:
        server = FakeServer()
        self.game = a_game()
        creds = Credentials(
            server_url="https://tw.example", username="mira", token=server.issue("mira").token
        )
        self.factory = scripted_factory(self.game, attempts)
        services = replace(fake_services(tmp_path, server, creds), connection_factory=self.factory)
        self.services = services
        self.prompt = FakePrompt()
        self.screens = FakeScreens()
        out, self.buffer = story_out()
        self.session = PlaySession(
            services,
            TermIO(None, None, out),
            THEME,
            prompt_factory=lambda io, theme: self.prompt,
            screen_factory=lambda io, theme: self.screens,
            backoff=[0.0],
            sleep=lambda s: asyncio.sleep(0),
        )
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.session.run(self.game))

    def story(self) -> str:
        return self.buffer.getvalue()

    async def type(self, line: str | None) -> None:
        await self.prompt.lines.put(line)
        await asyncio.sleep(0.005)

    async def leave(self) -> None:
        await self.type("/quit")
        assert self.task is not None
        await asyncio.wait_for(self.task, 2)


def connected(*script: object) -> FakeConnection:
    return FakeConnection([*script, STATUS])


async def test_a_turn_prints_its_blocks_in_order_under_a_rule(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None, "status")
    await t.type("I ask")
    assert conn.sent[-1] == Action(text="I ask") and t.prompt.pending == "I ask"
    for message in (
        NarrationChunk(text="STREAMING words"),
        block(1, "player", "I ask"),
        block(2, "roll", "Persuade 14 vs 12", tone="good"),
        block(3, "narration", "Haske rubs his beard."),
        block(4, "dialogue", '"Fools."', speaker="Haske"),
        TurnDone(suggestions=["Go", "Stay"]),
    ):
        conn.queue.put_nowait(message)
    await until(lambda: "1) Go" in t.story(), "suggestions")
    story = t.story()
    order = [
        "── Turn 1 ",
        "▸ You  I ask",
        "🎲 Persuade",
        "Haske rubs",
        'Haske: "Fools."',
        "1) Go   2) Stay",
    ]
    positions = [story.index(part) for part in order]
    assert positions == sorted(positions)
    assert "STREAMING" not in story and t.prompt.cleared == 1
    await t.leave()


async def test_narration_streams_in_the_live_area_then_clears(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("I wait")
    conn.queue.put_nowait(NarrationChunk(text="Rain "))
    conn.queue.put_nowait(NarrationChunk(text="falls."))
    await until(lambda: t.prompt.live == "Rain falls.")
    assert t.prompt.extra == "The game master is thinking…"
    conn.queue.put_nowait(block(1, "narration", "Rain falls."))
    conn.queue.put_nowait(TurnDone())
    await until(lambda: t.prompt.cleared == 1 and t.prompt.live == "")
    await t.leave()


async def test_a_digit_sends_that_suggestion(tmp_path: Path) -> None:
    conn = connected(TurnDone(suggestions=["Follow the road", "Ask about smugglers"]))
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("2")
    assert conn.sent[-1] == Action(text="Ask about smugglers")
    await t.leave()


async def test_an_action_while_the_gm_is_busy_is_refused(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("I wait")
    await t.type("I wait more")
    assert "Wait for the game master to finish." in t.story()
    assert [m for m in conn.sent if isinstance(m, Action)] == [Action(text="I wait")]
    await t.type("/party")
    assert conn.sent[-1] == Command(name="party")
    await t.leave()


async def test_command_replies_print_as_cards(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("/look")
    conn.queue.put_nowait(Panel(panel="look", title="Wendt", rows=[("Haske", "ferryman")]))
    await until(lambda: "Wendt" in t.story())
    assert "── Wendt" in t.story() and "Haske  ferryman" in t.story()
    await t.leave()


async def test_help_fills_the_suggestions_quietly_and_merges_local_commands(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: Command(name="help") in conn.sent, "the quiet /help")
    help_panel = Panel(panel="help", title="Commands", rows=[("/sheet [who]", "every stat")])
    conn.queue.put_nowait(help_panel)
    await until(lambda: t.prompt.commands == [("/sheet [who]", "every stat")])
    assert "Commands" not in t.story()  # the quiet one is not printed
    await t.type("/help")
    conn.queue.put_nowait(help_panel)
    await until(lambda: "Commands" in t.story())
    assert "/sheet [who]" in t.story() and "/quit, /q" in t.story()
    await t.leave()


async def test_opening_prints_the_recap_and_the_last_three_turns(tmp_path: Path) -> None:
    backlog = [block(n, "narration", f"Turn {n} happened.", turn=n) for n in range(1, 7)]
    backlog.append(block(7, "system", "Previously: Mira reached Wendt.", turn=6))
    conn = connected(*backlog)
    lost = ConnectionLostError(reason_for(1006))
    again = connected()
    t = Table(tmp_path, [conn, again])
    t.start()
    await until(lambda: t.prompt.status is not None)
    story = t.story()
    assert "Turn 1 happened" not in story and "Turn 3 happened" not in story
    assert all(f"Turn {n} happened" in story for n in (4, 5, 6))
    assert "Previously: Mira reached Wendt." in story and "… 3 earlier turns" in story
    conn.queue.put_nowait(lost)
    await until(lambda: len(t.factory.after_seqs) == 2, "the reconnect")
    assert t.factory.after_seqs == [0, 7]
    await t.leave()


async def test_reconnect_prints_only_new_blocks(tmp_path: Path) -> None:
    first = connected(block(1, "narration", "Old news.", turn=1))
    lost = ConnectionLostError(reason_for(1006))
    second = connected(
        block(1, "narration", "Old news.", turn=1), block(2, "narration", "Fresh.", turn=2)
    )
    t = Table(tmp_path, [first, second])
    t.start()
    await until(lambda: t.prompt.status is not None)
    first.queue.put_nowait(lost)
    await until(lambda: "Fresh." in t.story(), "the new block")
    story = t.story()
    assert story.count("Old news.") == 1
    assert "Connection lost." in story and "Reconnected." in story
    await t.leave()


async def test_refused_connection_ends_with_the_reason(tmp_path: Path) -> None:
    t = Table(tmp_path, [OpenRefusedError(reason_for(4004))])
    t.start()
    await until(lambda: "This game no longer exists." in t.story())
    assert "Press Enter to return to your games." in t.story()
    await t.type("")
    assert t.task is not None
    await asyncio.wait_for(t.task, 2)


async def test_logged_out_forgets_the_token(tmp_path: Path) -> None:
    t = Table(tmp_path, [OpenRefusedError(reason_for(4003))])
    t.start()
    await until(lambda: "Press Enter" in t.story())
    assert t.services.store.load().token is None
    await t.type("")


async def test_quit_and_ctrl_d_leave_and_close_the_connection(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.leave()
    assert conn.closed
    conn2 = connected()
    t2 = Table(tmp_path, [conn2])
    t2.start()
    await until(lambda: t2.prompt.status is not None)
    await t2.type(None)  # Ctrl+D
    assert t2.task is not None
    await asyncio.wait_for(t2.task, 2)
    assert conn2.closed


async def test_a_screen_points_to_the_classic_client(tmp_path: Path) -> None:
    from taleweaver_protocol import ShopView

    shop = ScreenState(screen="shop", view=ShopView.model_validate(SHOP))
    conn = connected(shop, shop)
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    line = "This screen isn't in the inline client yet: play it with plain taleweaver."
    assert t.story().count(line) == 1
    await t.leave()


async def test_an_error_ends_the_wait(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("I wait")
    conn.queue.put_nowait(ErrorMessage(code="busy", message="Something went wrong."))
    await until(lambda: "Something went wrong." in t.story())
    await t.type("I try again")
    assert conn.sent[-1] == Action(text="I try again")
    await t.leave()


async def test_a_running_turn_while_opening_keeps_the_cut_and_drops_nothing(tmp_path: Path) -> None:
    turn7 = [block(20, "player", "I run", turn=7), block(21, "narration", "Turn 7 ran.", turn=7)]
    backlog = [block(n, "narration", f"Turn {n} happened.", turn=n) for n in range(1, 7)]
    script = [
        *turn7,  # the running turn committed between attaching and reading the backlog
        *backlog[:3],
        NarrationChunk(text="streaming meanwhile"),
        *backlog[3:],
    ]
    conn = connected(*script)
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    story = t.story()
    assert "Turn 1 happened" not in story and "Turn 4 happened" not in story
    assert "Turn 5 happened" in story and "Turn 6 happened" in story and "Turn 7 ran." in story
    assert story.index("Turn 5 happened") < story.index("Turn 7 ran.")  # in seq order
    assert t.prompt.live_shown == ["streaming meanwhile"]
    await t.leave()


SHOP = {
    "merchant": "harl",
    "merchant_name": "Harl",
    "attitude": "friendly",
    "haggle": "",
    "can_haggle": True,
    "member": "hero",
    "members": [["hero", "Mira"]],
    "wares": [],
    "bag": [],
    "buys": {},
    "sells": {},
    "total": 0,
    "coins": 5,
    "currency": "gold",
    "problem": "",
    "done": "",
}
CAMP = {
    "members": [
        {
            "id": "hero",
            "name": "Mira",
            "level": 1,
            "hp": "30/40",
            "mp": "5/10",
            "xp": "0/100",
            "points": 0,
            "down": False,
        }
    ],
    "when": "Day 1, 09:00",
    "place": "Wendt",
    "usable": [],
}


def camp_state() -> ScreenState:
    from taleweaver_protocol import CampView

    return ScreenState(screen="camp", view=CampView.model_validate(CAMP))


async def test_a_screen_interrupts_the_prompt_and_comes_back(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    conn.queue.put_nowait(camp_state())
    await until(lambda: t.screens.made and t.screens.made[0].running, "the camp screen")
    assert t.prompt.interrupted == 1
    t.screens.made[0].close(None)
    await t.type("/party")  # the prompt is back
    assert conn.sent[-1] == Command(name="party")
    await t.leave()


async def test_camp_choices_route(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    for choice, sent in (
        (("rest", ""), Action(text="We make camp and rest.")),
        (("gear", "hero"), Command(name="gear", args=["hero"])),
        (("levelup", "hero"), Command(name="levelup", args=["hero"])),
    ):
        conn.queue.put_nowait(camp_state())
        await until(lambda: t.screens.made and t.screens.made[-1].running)
        t.screens.made[-1].close(choice)
        await until(lambda sent=sent: conn.sent[-1] == sent, str(sent))
        if isinstance(sent, Action):
            conn.queue.put_nowait(TurnDone())  # the rest's turn ends
            await asyncio.sleep(0.01)
    await t.leave()


async def test_loot_g_sends_gear(tmp_path: Path) -> None:
    loot = ScreenState(screen="loot", view=LootView(items=[], coins=5, currency="gold"))
    conn = connected(loot)
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.screens.made and t.screens.made[0].running)
    t.screens.made[0].close("gear")
    await until(lambda: conn.sent[-1] == Command(name="gear"))
    await t.leave()


async def test_story_prints_while_a_screen_is_open(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    conn.queue.put_nowait(camp_state())
    await until(lambda: t.screens.made and t.screens.made[0].running)
    conn.queue.put_nowait(block(9, "change", "Mira rests."))
    await until(lambda: "Mira rests." in t.story())
    assert t.screens.made[0].running
    t.screens.made[0].close(None)
    await t.leave()


async def test_an_overlong_paste_is_a_message_not_a_crash(tmp_path: Path) -> None:
    conn = connected()
    t = Table(tmp_path, [conn])
    t.start()
    await until(lambda: t.prompt.status is not None)
    await t.type("x" * 3000)
    assert "That's too long or not valid." in t.story()
    await t.type("/party")
    assert conn.sent[-1] == Command(name="party")
    await t.leave()
