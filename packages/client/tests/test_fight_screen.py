"""The fight and loot screens: pure renderers, then keys through Textual's pilot."""

from typing import Any

from taleweaver_client.ui.fight import (
    FightScreen,
    group_choices,
    hp_bar,
    render_side,
    render_turn_order,
)
from taleweaver_client.ui.loot import LootScreen
from taleweaver_protocol import FightChoice, FightCombatant, FightView, LootItem, LootView
from textual.app import App
from textual.screen import Screen
from textual.widgets import OptionList, RichLog, Static


def fighter(id: str, name: str, side: str = "party", **kw: Any) -> FightCombatant:
    base: dict[str, Any] = {
        "id": id,
        "name": name,
        "side": side,
        "hp": 30,
        "max_hp": 44,
        "mp": 5,
        "max_mp": 11 if side == "party" else 0,
        "alive": True,
        "boss": False,
        "statuses": [],
    }
    return FightCombatant.model_validate(base | kw)


CHOICES = [
    FightChoice(index=0, label="Attack Wolf A"),
    FightChoice(index=1, label="Cleave → all foes", group="abilities", detail="2 MP"),
    FightChoice(index=2, label="Howl on Wolf A", group="abilities"),
    FightChoice(index=3, label="Use Potion on Mira", group="items", detail="2 left"),
    FightChoice(index=4, label="Defend"),
    FightChoice(index=5, label="Flee"),
]


def a_view(**kw: Any) -> FightView:
    base: dict[str, Any] = {
        "actor": "Mira",
        "combatants": [
            fighter("hero", "Mira"),
            fighter(
                "wolf#1", "Wolf A", "enemy", boss=True, statuses=["Stun"], known=["weak: Fire"]
            ),
            fighter("wolf#2", "Wolf B", "enemy", hp=0, alive=False),
        ],
        "next_up": ["Mira", "Wolf A", "Mira"],
        "turn_order": ["hero", "wolf#1", "hero"],
        "choices": CHOICES,
        "log": ["Wolf A bites Mira for 3."],
        "outcome": "",
        "rating": "fair (60% win)",
        "step": 3,
    }
    return FightView.model_validate(base | kw)


# --- pure renderers ---------------------------------------------------------------


def test_hp_bar_edges() -> None:
    assert hp_bar(0, 44).count("█") == 0 and len(hp_bar(0, 44)) == 10
    assert hp_bar(1, 44).count("█") == 1
    assert hp_bar(44, 44) == "█" * 10


def test_turn_order_marks_the_actor() -> None:
    text = render_turn_order(a_view())
    assert text.plain == "Turn order  ▶Mira \u203a Wolf A \u203a Mira"
    styles = {text.plain[s.start : s.end]: str(s.style) for s in text.spans}
    assert "reverse" in styles["▶Mira"] and "red" in styles["Wolf A"]
    assert render_turn_order(a_view(actor="")).plain.startswith("Turn order  Mira")


def test_sides_show_boss_statuses_known_and_down() -> None:
    foes = render_side(a_view(), "enemy").plain
    assert "Wolf A ★" in foes and "[Stun]" in foes and "weak: Fire" in foes
    assert "Wolf B" in foes and "down" in foes and "MP" not in foes
    party = render_side(a_view(), "party").plain
    assert "Mira" in party and "HP 30/44" in party and "MP 5/11" in party
    assert "Wolf" not in party


def test_choices_grouped_in_server_order() -> None:
    groups = group_choices(a_view())
    assert list(groups) == ["actions", "abilities", "items"]
    assert [c.index for c in groups["actions"]] == [0, 4, 5]
    assert [c.index for c in groups["abilities"]] == [1, 2]
    assert [c.index for c in groups["items"]] == [3]


# --- the screen, with keys -------------------------------------------------------


class Host(App[None]):
    def __init__(self, first: Screen[None]) -> None:
        super().__init__()
        self.first = first

    def on_mount(self) -> None:
        self.push_screen(self.first)


def fight_host(view: FightView) -> tuple[Host, FightScreen, list[tuple[int, int]]]:
    picks: list[tuple[int, int]] = []

    async def pick(choice: int, step: int) -> None:
        picks.append((choice, step))

    screen = FightScreen(view, pick)
    return Host(screen), screen, picks


async def test_enter_and_digits_pick_with_the_step() -> None:
    app, screen, picks = fight_host(a_view())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert picks == [(0, 3)]
        screen.update_view(a_view(step=4))
        await pilot.press("tab", "2")
        await pilot.pause()
    assert picks == [(0, 3), (2, 4)]


async def test_one_pick_in_flight() -> None:
    app, screen, picks = fight_host(a_view())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("enter", "enter", "3")
        await pilot.pause()
        assert picks == [(0, 3)]
        screen.show_error("That screen is out of date — choose again.")
        await pilot.pause()
        assert "out of date" in str(screen.query_one("#notice", Static).render())
        await pilot.press("2")
        await pilot.pause()
    assert picks == [(0, 3), (4, 3)]


async def test_tabs_cycle_and_skip_back_from_an_empty_tab() -> None:
    app, screen, _ = fight_host(a_view())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("tab")
        assert screen.tab == "abilities"
        await pilot.press("right")
        assert screen.tab == "items"
        await pilot.press("tab")
        assert screen.tab == "actions"
        await pilot.press("left")
        assert screen.tab == "items"
        no_items = [c for c in CHOICES if c.group != "items"]
        screen.update_view(a_view(choices=no_items, step=4))
        await pilot.pause()
        assert screen.tab == "actions"
        assert screen.query_one("#choices", OptionList).option_count == 3


async def test_escape_refuses_until_the_outcome_then_closes() -> None:
    app, screen, picks = fight_host(a_view())
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert "Finish the fight first." in str(screen.query_one("#notice", Static).render())
        screen.update_view(a_view(outcome="victory", actor="", choices=[], step=9))
        await pilot.pause()
        shown = str(screen.query_one("#tabs", Static).render())
        assert "Victory" in shown and "Enter: continue" in shown
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not screen
    assert picks == []


async def test_log_lines_are_not_repeated() -> None:
    app, screen, _ = fight_host(a_view(log=["a", "b"]))
    async with app.run_test(size=(120, 40)) as pilot:
        log = screen.query_one("#log", RichLog)
        await pilot.pause()
        assert len(log.lines) == 2
        screen.update_view(a_view(log=["a", "b"]))  # the same step again (a reconnect)
        await pilot.pause()
        assert len(log.lines) == 2
        screen.update_view(a_view(log=["a", "b", "c"]))  # more of the same step
        await pilot.pause()
        assert len(log.lines) == 3
        screen.update_view(a_view(log=["d"], step=4))  # a new step: all new
        await pilot.pause()
        assert len(log.lines) == 4


async def test_crowded_fight_fits_80x24() -> None:
    party = [fighter(f"p{i}", f"Member {i}", statuses=["Guard"]) for i in range(4)]
    foes = [fighter(f"f{i}", f"Foe {i}", "enemy", known=["weak: Fire"]) for i in range(6)]
    choices = [FightChoice(index=i, label=f"Attack Foe {i}") for i in range(12)]
    view = a_view(combatants=party + foes, choices=choices, actor="Member 0")
    app, screen, _ = fight_host(view)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        options = screen.query_one("#choices", OptionList).region
        tabs = screen.query_one("#tabs", Static)
        assert options.height >= 3 and options.bottom <= 24
        assert tabs.region.height >= 1 and "Member 0" in str(tabs.render())


async def test_loot_screen_lists_items_and_coin_and_closes() -> None:
    view = LootView(
        items=[
            LootItem(name="Potion", count=2, rows=[("Use", "heal 10"), ("Price", "8")]),
            LootItem(name="Dagger", count=1, rows=[("Slot", "main hand")]),
        ],
        coins=5,
        currency="gold",
    )
    screen = LootScreen(view)
    app = Host(screen)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        shown = str(screen.query_one("#loot", Static).render())
        assert "Loot" in shown and "+5 gold" in shown and "Potion \u00d72" in shown
        assert "Use  heal 10" in shown and "Dagger" in shown and "Dagger \u00d7" not in shown
        assert "Enter: continue" in shown
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is not screen


async def test_loot_g_asks_for_gear() -> None:
    results: list[object] = []

    class Picker(App[None]):
        def on_mount(self) -> None:
            self.push_screen(
                LootScreen(LootView(items=[], coins=5, currency="gold")), results.append
            )

    app = Picker()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        shown = str(app.screen.query_one("#loot", Static).render())
        assert "g gear" in shown
        await pilot.press("g")
        await pilot.pause()
    assert results == ["gear"]
