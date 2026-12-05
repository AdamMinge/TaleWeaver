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
    await until(lambda: " 2  Stay" in t.story(), "suggestions")
    story = t.story()
    order = [
        "╶─ turn 1 ",
        "▸ You  I ask",
        "◇ Persuade",
        "Haske rubs",
        '❝ Haske  "Fools."',
        " 1  Go",
        " 2  Stay",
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
    assert "╭─ Wendt" in t.story() and "Haske  ferryman" in t.story()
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
    assert "/sheet [who]" in t.story() and "/quit  " in t.story() and "/q," not in t.story()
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


# --- fights ---------------------------------------------------------------------------


def fight_state(step: int = 0, outcome: str = "", log: list[str] | None = None) -> ScreenState:
    from taleweaver_protocol import FightView

    view = {
        "actor": "" if outcome else "Mira",
        "combatants": [],
        "next_up": [],
        "choices": [] if outcome else [{"index": 0, "label": "Attack"}],
        "log": log or [],
        "outcome": outcome,
        "rating": "fair",
        "step": step,
    }
    return ScreenState(screen="fight", view=FightView.model_validate(view))


def loot_state() -> ScreenState:
    return ScreenState(screen="loot", view=LootView(items=[], coins=5, currency="gold"))


async def fight_table(tmp_path: Path, *attempts: object) -> Table:
    t = Table(tmp_path, list(attempts))
    t.start()
    await until(lambda: t.prompt.status is not None)
    return t


async def test_a_fight_screen_opens_updates_and_sends_intents(tmp_path: Path) -> None:
    from taleweaver_protocol import ScreenIntent

    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    await fight.send(0, 0)
    assert conn.sent[-1] == ScreenIntent(screen="fight", choice=0, step=0)
    conn.queue.put_nowait(fight_state(step=1, log=["Mira hits."]))
    await until(lambda: len(fight.views) == 2)
    assert len(t.screens.made) == 1
    fight.close(None)
    await t.leave()


async def test_victory_then_loot_then_the_story(tmp_path: Path) -> None:
    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    conn.queue.put_nowait(fight_state(step=3, outcome="victory"))
    conn.queue.put_nowait(loot_state())
    conn.queue.put_nowait(block(5, "narration", "The wolf lies still.", turn=2))
    conn.queue.put_nowait(TurnDone(suggestions=["Skin it"]))
    await until(lambda: " 1  Skin it" in t.story())
    assert not [s for s in t.screens.made if s.kind == "loot"]  # not over the fight
    fight.close(None)
    await until(lambda: [s for s in t.screens.made if s.kind == "loot"], "the loot after")
    loot = t.screens.last("loot")
    await until(lambda: loot.running)
    loot.close(None)
    assert "The wolf lies still." in t.story()
    await t.leave()


async def test_a_defeat_opens_no_loot(tmp_path: Path) -> None:
    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    conn.queue.put_nowait(fight_state(step=2, outcome="defeat"))
    await until(lambda: len(fight.views) == 2)
    fight.close(None)
    await asyncio.sleep(0.02)
    assert [s.kind for s in t.screens.made] == ["fight"]
    await t.leave()


async def test_bad_intent_shows_on_the_fight_screen(tmp_path: Path) -> None:
    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    conn.queue.put_nowait(ErrorMessage(code="stale", message="That screen is out of date."))
    await until(lambda: fight.errors == ["That screen is out of date."])
    fight.close(None)
    await t.leave()


async def test_reconnect_mid_fight_updates_the_open_screen(tmp_path: Path) -> None:
    first = connected(fight_state(log=["a"]))
    second = connected(fight_state(log=["a"]))
    t = await fight_table(tmp_path, first, second)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    first.queue.put_nowait(ConnectionLostError(reason_for(1006)))
    await until(lambda: fight.waiting_text == "Reconnecting…" or len(fight.views) == 2)
    await until(lambda: len(fight.views) == 2, "the resent fight")
    assert len(t.screens.made) == 1 and not fight.ended
    fight.close(None)
    await t.leave()


async def test_reconnect_after_the_fight_ended_says_so(tmp_path: Path) -> None:
    first = connected(fight_state())
    second = connected()  # no fight resent: it ended meanwhile
    t = await fight_table(tmp_path, first, second)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    first.queue.put_nowait(ConnectionLostError(reason_for(1006)))
    await until(lambda: fight.ended == "The fight is over.", "told")
    assert t.story().rstrip().endswith("The fight is over.")
    fight.close(None)
    await t.leave()


async def test_a_status_line_before_the_fight_on_reconnect_keeps_the_fight(tmp_path: Path) -> None:
    first = connected(fight_state())
    second = FakeConnection([fight_state(step=1), STATUS])
    t = await fight_table(tmp_path, first, second)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    first.queue.put_nowait(ConnectionLostError(reason_for(1006)))
    await until(lambda: len(fight.views) == 2)
    await asyncio.sleep(0.02)
    assert not fight.ended
    fight.close(None)
    await t.leave()


async def test_a_connection_ended_for_good_mid_fight_lets_the_player_out(tmp_path: Path) -> None:
    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    conn.queue.put_nowait(ConnectionLostError(reason_for(4001)))
    await until(lambda: fight.ended == reason_for(4001).message)
    fight.close(None)
    await t.type("")  # "Press Enter to return to your games."
    assert t.task is not None
    await asyncio.wait_for(t.task, 2)


async def test_no_other_screen_over_a_fight(tmp_path: Path) -> None:
    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    conn.queue.put_nowait(camp_state())
    await asyncio.sleep(0.02)
    assert [s.kind for s in t.screens.made] == ["fight"]
    fight.close(None)
    await t.leave()


# --- shops, gear and level-up -----------------------------------------------------------

LEVELUP = {
    "member": "hero",
    "members": [["hero", "Mira"]],
    "level": 2,
    "xp": "0/200",
    "attribute_points": 1,
    "skill_points": 0,
    "ability_picks": 0,
    "attributes": [],
    "skills": [],
    "abilities": [],
    "raises": {},
    "ranks": {},
    "learn": [],
    "preview": [],
    "problem": "",
    "done": "",
}
GEAR = {
    "member": "hero",
    "members": [["hero", "Mira"]],
    "worn": [],
    "bag": [],
    "stats": [],
    "hp": "30/40",
    "mp": "5/10",
    "done": "",
}


def levelup_state() -> ScreenState:
    from taleweaver_protocol import LevelUpView

    return ScreenState(screen="levelup", view=LevelUpView.model_validate(LEVELUP))


def shop_state(**kw: Any) -> ScreenState:
    from taleweaver_protocol import ShopView

    return ScreenState(screen="shop", view=ShopView.model_validate(SHOP | kw))


def gear_state() -> ScreenState:
    from taleweaver_protocol import GearView

    return ScreenState(screen="gear", view=GearView.model_validate(GEAR))


async def test_a_shop_state_opens_and_updates_the_shop_screen(tmp_path: Path) -> None:
    from taleweaver_protocol import ShopIntent

    conn = connected(shop_state())
    t = await fight_table(tmp_path, conn)
    shop = t.screens.last("shop")
    await until(lambda: shop.running)
    intent = ShopIntent(merchant="harl", action="look", buys={"potion": 1})
    await shop.send(intent)
    assert conn.sent[-1] == intent
    conn.queue.put_nowait(shop_state(done="Mira buys Potion from Harl."))
    await until(lambda: len(shop.views) == 2)
    assert len(t.screens.made) == 1
    shop.close(None)
    await t.leave()


async def test_bad_intent_shows_on_the_shop_screen(tmp_path: Path) -> None:
    conn = connected(shop_state())
    t = await fight_table(tmp_path, conn)
    shop = t.screens.last("shop")
    await until(lambda: shop.running)
    conn.queue.put_nowait(ErrorMessage(code="bad", message="Harl isn't trading here now."))
    await until(lambda: shop.errors == ["Harl isn't trading here now."])
    shop.close(None)
    await t.leave()


async def test_a_shop_resyncs_after_a_reconnect(tmp_path: Path) -> None:
    first = connected(shop_state())
    second = connected()
    t = await fight_table(tmp_path, first, second)
    shop = t.screens.last("shop")
    await until(lambda: shop.running)
    first.queue.put_nowait(ConnectionLostError(reason_for(1006)))
    await until(lambda: shop.resynced == 1, "the resync")
    shop.close(None)
    await t.leave()


async def test_a_gear_state_opens_the_gear_screen(tmp_path: Path) -> None:
    from taleweaver_protocol import GearIntent

    conn = connected(gear_state())
    t = await fight_table(tmp_path, conn)
    gear = t.screens.last("gear")
    await until(lambda: gear.running)
    intent = GearIntent(member="hero", action="look")
    await gear.send(intent)
    assert conn.sent[-1] == intent
    gear.close(None)
    await t.leave()


async def test_loot_g_opens_gear(tmp_path: Path) -> None:
    conn = connected(loot_state())
    t = await fight_table(tmp_path, conn)
    loot = t.screens.last("loot")
    await until(lambda: loot.running)
    loot.close("gear")
    await until(lambda: conn.sent[-1] == Command(name="gear"))
    conn.queue.put_nowait(gear_state())
    await until(lambda: [s for s in t.screens.made if s.kind == "gear"], "the gear screen")
    t.screens.last("gear").close(None)
    await t.leave()


async def test_a_screen_closed_while_waiting_stays_closed(tmp_path: Path) -> None:
    conn = connected(shop_state())
    t = await fight_table(tmp_path, conn)
    shop = t.screens.last("shop")
    await until(lambda: shop.running)
    shop.set_waiting("…")
    shop.close(None)  # closed while its look was out
    conn.queue.put_nowait(shop_state(done="late answer"))
    await asyncio.sleep(0.02)
    assert [s.kind for s in t.screens.made] == ["shop"]
    conn.queue.put_nowait(shop_state())  # a new one, asked for again: it opens
    await until(lambda: len(t.screens.made) == 2)
    t.screens.made[-1].close(None)
    await t.leave()


async def test_a_levelup_state_opens_the_levelup_screen(tmp_path: Path) -> None:
    from taleweaver_protocol import LevelUpIntent

    conn = connected(levelup_state())
    t = await fight_table(tmp_path, conn)
    screen = t.screens.last("levelup")
    await until(lambda: screen.running)
    intent = LevelUpIntent(member="hero", action="look", raises={"might": 1})
    await screen.send(intent)
    assert conn.sent[-1] == intent
    assert "isn't in the inline client" not in t.story()
    screen.close(None)
    await t.leave()


# --- review fixes -------------------------------------------------------------------------


async def test_asking_again_reopens_a_screen_closed_while_waiting(tmp_path: Path) -> None:
    conn = connected(shop_state())
    t = await fight_table(tmp_path, conn)
    shop = t.screens.last("shop")
    await until(lambda: shop.running)
    shop.set_waiting("…")
    shop.close(None)  # its answer died with a dropped connection: none comes
    await t.type("/shop harl")
    conn.queue.put_nowait(shop_state())
    await until(lambda: len(t.screens.made) == 2, "the shop asked for again")
    t.screens.made[-1].close(None)
    await t.leave()


async def test_loot_gear_reopens_a_gear_screen_closed_while_waiting(tmp_path: Path) -> None:
    conn = connected(gear_state())
    t = await fight_table(tmp_path, conn)
    gear = t.screens.last("gear")
    await until(lambda: gear.running)
    gear.set_waiting("…")
    gear.close(None)
    conn.queue.put_nowait(loot_state())
    await until(lambda: [s for s in t.screens.made if s.kind == "loot"])
    loot = t.screens.last("loot")
    await until(lambda: loot.running)
    loot.close("gear")
    await until(lambda: conn.sent[-1] == Command(name="gear"))
    conn.queue.put_nowait(gear_state())
    await until(lambda: len([s for s in t.screens.made if s.kind == "gear"]) == 2)
    t.screens.last("gear").close(None)
    await t.leave()


async def test_camp_open_during_a_reconnect_keeps_its_keys(tmp_path: Path) -> None:
    first = connected(camp_state())
    second = connected()
    t = await fight_table(tmp_path, first, second)
    camp = t.screens.last("camp")
    await until(lambda: camp.running)
    first.queue.put_nowait(ConnectionLostError(reason_for(1006)))
    await until(lambda: "Reconnected." in t.story())
    assert not camp.waiting
    camp.close(None)
    await t.leave()


async def test_a_fight_that_starts_while_a_shop_is_open_takes_over(tmp_path: Path) -> None:
    conn = connected(shop_state())
    t = await fight_table(tmp_path, conn)
    shop = t.screens.last("shop")
    await until(lambda: shop.running)
    conn.queue.put_nowait(fight_state())
    await until(lambda: [s for s in t.screens.made if s.kind == "fight"], "the fight")
    fight = t.screens.last("fight")
    await until(lambda: fight.running, "the fight running")
    assert not shop.running
    fight.close(None)
    conn.queue.put_nowait(shop_state())  # the shop isn't dropped afterwards
    await until(lambda: len([s for s in t.screens.made if s.kind == "shop"]) == 2)
    t.screens.last("shop").close(None)
    await t.leave()


async def test_screens_get_the_status_line(tmp_path: Path) -> None:
    conn = connected(fight_state())
    t = await fight_table(tmp_path, conn)
    fight = t.screens.last("fight")
    await until(lambda: fight.running)
    assert "♥ 30/40" in fight.status_line().plain
    fight.close(None)
    await t.leave()


async def test_play_uses_the_catalogue(tmp_path: Path) -> None:
    from taleweaver_protocol import CatalogEntry, CommandCatalog

    catalog = CommandCatalog(
        commands=[CatalogEntry(name="sheet", usage="/sheet [who]", help="every stat")],
        members=["Mira", "Odo"],
    )
    conn = connected(catalog)
    t = await fight_table(tmp_path, conn)
    await until(lambda: t.prompt.catalog == catalog)
    assert t.prompt.panel.members == ["Mira", "Odo"]
    t.prompt.panel.open = True
    t.prompt.on_fetch("stats", "")
    await until(lambda: Command(name="stats") in conn.sent)
    assert Command(name="party") not in conn.sent  # the members came with the catalogue
    await t.leave()


async def test_the_first_command_is_sent_once_after_connecting(tmp_path: Path) -> None:
    conn, again = connected(), connected()
    t = Table(tmp_path, [conn, again])
    t.game = t.game.model_copy(update={"sandbox": True})
    t.task = asyncio.create_task(t.session.run(t.game, "/shop haske"))
    await until(lambda: Command(name="shop", args=["haske"]) in conn.sent, "the first command")
    conn.queue.put_nowait(ConnectionLostError(reason_for(1006)))
    await until(lambda: len(t.factory.after_seqs) == 2, "the reconnect")
    await until(lambda: t.prompt.status is not None)
    await asyncio.sleep(0.02)
    assert conn.sent.count(Command(name="shop", args=["haske"])) == 1
    assert not any(isinstance(m, Command) and m.name == "shop" for m in again.sent)
    await t.leave()


async def test_a_test_game_says_test_in_the_status_line(tmp_path: Path) -> None:
    t = Table(tmp_path, [connected()])
    t.game = t.game.model_copy(update={"sandbox": True})
    t.start()
    await until(lambda: t.prompt.status is not None)
    assert "TEST" in t.prompt.extra
    await t.leave()
