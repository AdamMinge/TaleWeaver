"""The inline fight screen: pure renderers, then keys through prompt_toolkit's pipe."""

import asyncio
from typing import Any

from taleweaver_client.term.frame import CHOSEN
from taleweaver_client.term.screens.fight import (
    NEXT,
    FightScreen,
    group_actions,
    group_choices,
    render_side,
    render_turn_order,
)
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import FightChoice, FightCombatant, FightView
from term_helpers import ENTER, ESC, TAB, term

THEME = Theme(DARK, color=True)
PLAIN = Theme(DARK, color=False)
RIGHT, LEFT, DOWN = "\x1b[C", "\x1b[D", "\x1b[B"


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


ARROW = chr(0x2192)
CHOICES = [
    FightChoice(index=0, label="Attack Wolf A"),
    FightChoice(index=1, label=f"Cleave {ARROW} all foes", group="abilities", detail="2 MP"),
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


def shown(screen: FightScreen, rows: int = 40, columns: int = 120) -> str:
    return "".join(part for _, part, *_ in screen.render(rows, columns))


class Picks:
    def __init__(self) -> None:
        self.made: list[tuple[int, int]] = []

    async def __call__(self, choice: int, step: int) -> None:
        self.made.append((choice, step))


async def press(screen: FightScreen, pipe: Any, keys: str) -> None:
    pipe.send_text(keys)
    await asyncio.sleep(0.15)  # past the 0.05 s a lone Esc waits


# --- pure renderers ---------------------------------------------------------------


def test_turn_order_marks_the_actor() -> None:
    text = render_turn_order(a_view(), THEME)
    assert text.plain == f"▶ Mira {NEXT} Wolf A {NEXT} Mira"
    styles = {text.plain[s.start : s.end]: str(s.style) for s in text.spans}
    assert DARK.gold in styles["▶ Mira"] and DARK.red in styles["Wolf A"]
    assert render_turn_order(a_view(actor=""), THEME).plain.startswith("Mira")


def test_sides_show_boss_statuses_known_and_down() -> None:
    lines, optional = render_side(a_view(), "enemy", THEME)
    foes = "\n".join(line.plain for line in lines)
    assert "★ Wolf A" in foes and "Stun" in foes and "weak: Fire" in foes
    assert "✝ Wolf B" in foes and "down" in foes and "◆" not in foes
    assert optional == frozenset({1})  # the statuses line goes first when short of rows
    party_lines, _ = render_side(a_view(), "party", THEME)
    party = "\n".join(line.plain for line in party_lines)
    assert "▶ Mira" in party and "♥" in party and "30/44" in party and "◆" in party
    assert "5/11" in party and "Wolf" not in party


def test_choices_grouped_in_server_order() -> None:
    groups = group_choices(a_view())
    assert list(groups) == ["actions", "abilities", "items"]
    assert [c.index for c in groups["actions"]] == [0, 4, 5]
    assert [c.index for c in groups["abilities"]] == [1, 2]
    assert [c.index for c in groups["items"]] == [3]


# --- the screen, with keys -------------------------------------------------------


async def test_enter_and_digits_pick_with_the_step() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, a_view(), picks)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, ENTER)
        assert picks.made == [(0, 3)]
        screen.update_view(a_view(step=4))
        await press(screen, pipe, TAB + "2")
        assert picks.made == [(0, 3), (2, 4)]
        screen.close()
        await task


async def test_one_pick_in_flight() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, a_view(), picks)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, ENTER + ENTER + "3")
        assert picks.made == [(0, 3)]
        screen.show_error("That screen is out of date — choose again.")
        assert "out of date" in shown(screen)
        await press(screen, pipe, "2")
        assert picks.made == [(0, 3), (4, 3)]
        screen.close()
        await task


async def test_tabs_cycle_and_skip_back_from_an_empty_tab() -> None:
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, a_view(), Picks())
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, TAB)
        assert screen.tab == "abilities"
        await press(screen, pipe, RIGHT)
        assert screen.tab == "items"
        await press(screen, pipe, TAB)
        assert screen.tab == "actions"
        await press(screen, pipe, LEFT)
        assert screen.tab == "items"
        screen.update_view(a_view(choices=[c for c in CHOICES if c.group != "items"], step=4))
        assert screen.tab == "actions"
        assert "Defend" in shown(screen) and "Use Potion" not in shown(screen)
        screen.close()
        await task


async def test_escape_refuses_until_the_outcome_then_closes() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, a_view(), picks)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, ESC)
        assert not task.done() and "Finish the fight first." in shown(screen)
        screen.update_view(a_view(outcome="victory", actor="", choices=[], step=9))
        assert "VICTORY" in shown(screen) and "Enter: continue" in shown(screen)
        await press(screen, pipe, ESC)
        await asyncio.wait_for(task, 2)
    assert picks.made == []


async def test_an_ended_fight_shows_why_and_enter_closes() -> None:
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, a_view(), Picks())
        task = asyncio.create_task(screen.run())
        screen.end("The fight is over.")
        assert "The fight is over." in shown(screen) and "Enter: continue" in shown(screen)
        await press(screen, pipe, ENTER)
        await asyncio.wait_for(task, 2)


def test_log_lines_are_not_repeated() -> None:
    with term() as (io, _, _, _):
        screen = FightScreen(io, PLAIN, a_view(log=["a", "b"]), Picks())
        assert screen.log == ["a", "b"]
        screen.update_view(a_view(log=["a", "b"]))  # the same step again (a reconnect)
        assert screen.log == ["a", "b"]
        screen.update_view(a_view(log=["a", "b", "c"]))  # more of the same step
        assert screen.log == ["a", "b", "c"]
        screen.update_view(a_view(log=["d"], step=4))  # a new step: all new
        assert screen.log == ["a", "b", "c", "d"]
        assert "d" in shown(screen)


def test_crowded_fight_fits_80x24() -> None:
    party = [fighter(f"p{i}", f"Member {i}", statuses=["Guard"]) for i in range(4)]
    foes = [fighter(f"f{i}", f"Foe {i}", "enemy", known=["weak: Fire"]) for i in range(6)]
    choices = [FightChoice(index=i, label=f"Attack Foe {i}") for i in range(12)]
    view = a_view(combatants=party + foes, choices=choices, actor="Member 0")
    with term(rows=24, columns=80) as (io, _, _, _):
        drawn = shown(FightScreen(io, PLAIN, view, Picks()), rows=24, columns=80)
    lines = drawn.rstrip("\n").split("\n")
    assert len(lines) <= 23
    assert "Member 0's move" in drawn and "FIGHT" in drawn
    assert sum("Attack Foe" in line for line in lines) >= 3


def test_narrow_terminals_stack_the_sides() -> None:
    with term(rows=40, columns=60) as (io, _, _, _):
        narrow = shown(FightScreen(io, PLAIN, a_view(), Picks()), rows=40, columns=60)

    def side_by_side(drawn: str) -> list[str]:
        return [line for line in drawn.split("\n") if "▶ Mira" in line and "★ Wolf A" in line]

    assert not side_by_side(narrow)
    with term(rows=40, columns=120) as (io, _, _, _):
        wide = shown(FightScreen(io, PLAIN, a_view(), Picks()), rows=40, columns=120)
    assert side_by_side(wide)


# --- the framed look (plan 12) ---------------------------------------------------------------


def lines_of(view: FightView, rows: int, columns: int, cursor: int = 0) -> list[str]:
    with term(rows=rows, columns=columns) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, view, Picks())
        screen.cursor = cursor
        return shown(screen, rows=rows, columns=columns).rstrip("\n").split("\n")


def test_fight_draws_framed_sections_at_80x24() -> None:
    lines = lines_of(a_view(), 24, 80)
    assert lines[0].startswith("╭─ FIGHT") and lines[0].endswith("─ fair (60% win) ─╮")
    assert any("╭─ PARTY" in line and "╭─ FOES" in line for line in lines)
    assert any(line.startswith("╭─ Mira's move") and "[Actions]" in line for line in lines)
    joined = "\n".join(lines)
    assert f"{CHOSEN} 1" in joined and "★ Wolf A" in joined and "✝ Wolf B" in joined
    assert "♥" in joined and "▰" in joined and "weak: Fire" in joined
    assert all(len(line) <= 80 for line in lines) and len(lines) <= 23


def crowd(log: int = 0, choices: int = 12) -> FightView:
    party = [fighter(f"p{i}", f"Member {i}", statuses=["Guard"]) for i in range(4)]
    foes = [fighter(f"f{i}", f"Foe {i}", "enemy", known=["weak: Fire"]) for i in range(6)]
    picks = [FightChoice(index=i, label=f"Attack Foe {i}") for i in range(choices)]
    lines = [f"Foe {i % 6} bites Member {i % 4}." for i in range(log)]
    return a_view(combatants=party + foes, choices=picks, actor="Member 0", log=lines)


def test_fight_goes_compact_at_80x16() -> None:
    lines = lines_of(crowd(), 16, 80)
    joined = "\n".join(lines)
    assert "╭" not in joined and "━ PARTY" in joined and "━ Member 0's move" in joined
    assert f"{CHOSEN} 1" in joined and len(lines) <= 15


def test_a_big_fight_fits() -> None:
    lines = lines_of(crowd(log=30, choices=9), 24, 80, cursor=8)
    assert len(lines) <= 23 and all(len(line) <= 80 for line in lines)
    assert any(f"{CHOSEN} 9" in line for line in lines)
    assert any("bites" in line for line in lines)  # the newest log line stays


def test_the_outcome_replaces_the_move() -> None:
    lines = lines_of(a_view(outcome="victory", choices=[], actor=""), 24, 80)
    joined = "\n".join(lines)
    assert "╭─ VICTORY" in joined and "'s move" not in joined and "Enter: continue" in joined


# --- two-step moves: the action, then its target (plan 13) -----------------------------------


def tagged(
    index: int, label: str, action: str, name: str, target: str = "", **kw: Any
) -> FightChoice:
    return FightChoice(
        index=index, label=label, action=action, action_label=name, target=target, **kw
    )


TAGGED = [
    tagged(0, "Attack Wolf A", "attack", "Attack", "Wolf A"),
    tagged(1, "Attack Wolf B", "attack", "Attack", "Wolf B"),
    tagged(2, "Howl on Wolf A", "ability:howl", "Howl", "Wolf A", group="abilities"),
    tagged(3, "Howl on Wolf B", "ability:howl", "Howl", "Wolf B", group="abilities"),
    tagged(4, "Defend", "defend", "Defend"),
    tagged(5, "Flee", "flee", "Flee"),
]


def two_wolves(**kw: Any) -> FightView:
    foes = [fighter("wolf#1", "Wolf A", "enemy"), fighter("wolf#2", "Wolf B", "enemy", hp=10)]
    return a_view(**({"combatants": [fighter("hero", "Mira"), *foes], "choices": TAGGED} | kw))


def test_group_actions_keeps_order_and_untagged_choices_apart() -> None:
    groups = group_actions(TAGGED)
    assert [[c.index for c in g] for g in groups] == [[0, 1], [2, 3], [4], [5]]
    flat = group_actions(CHOICES)  # a 1.9 server: no action fields
    assert [[c.index for c in g] for g in flat] == [[c.index] for c in CHOICES]


def test_each_action_is_listed_once() -> None:
    lines = lines_of(two_wolves(), 24, 80)
    joined = "\n".join(lines)
    assert sum("Attack" in line and "Wolf" not in line for line in lines) == 1
    assert f"Attack {NEXT}" in joined and "Attack Wolf" not in joined
    defend = next(line for line in lines if "Defend" in line)
    assert NEXT not in defend


async def test_enter_on_a_single_target_action_picks_it() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), picks)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, DOWN + ENTER)  # Defend
        assert picks.made == [(4, 3)]
        screen.close()
        await task


async def test_enter_opens_the_targets_and_enter_picks_one() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), picks)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, ENTER)
        drawn = shown(screen)
        assert picks.made == [] and "Attack → whom?" in drawn
        assert "Esc back" in drawn  # the hint says how to go back
        assert "Wolf A" in drawn and "Wolf B" in drawn and "▰" in drawn
        await press(screen, pipe, DOWN + ENTER)
        assert picks.made == [(1, 3)]
        screen.close()
        await task


async def test_escape_goes_back_from_the_targets() -> None:
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), Picks())
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, ENTER)
        assert "whom?" in shown(screen)
        await press(screen, pipe, ESC)
        assert "whom?" not in shown(screen) and f"Attack {NEXT}" in shown(screen)
        await press(screen, pipe, ESC)
        assert not task.done() and "Finish the fight first." in shown(screen)
        screen.close()
        await task


async def test_digits_pick_within_each_step() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), picks)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, "1")
        assert "Attack → whom?" in shown(screen) and picks.made == []
        await press(screen, pipe, "2")
        assert picks.made == [(1, 3)]
        screen.close()
        await task


async def test_a_view_without_action_fields_keeps_the_flat_list() -> None:
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, a_view(), picks)
        assert "Attack Wolf A" in shown(screen) and f"Attack Wolf A {NEXT}" not in shown(screen)
        task = asyncio.create_task(screen.run())
        await press(screen, pipe, ENTER)
        assert picks.made == [(0, 3)]
        screen.close()
        await task


def test_a_new_view_closes_a_target_step_whose_action_is_gone() -> None:
    with term(rows=40, columns=120) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), Picks())
        screen.aiming = "attack"
        assert "whom?" in shown(screen)
        screen.update_view(two_wolves(choices=[c for c in TAGGED if c.action != "attack"], step=4))
        assert screen.aiming is None and "whom?" not in shown(screen)


# --- plan 14: the target step's edges -------------------------------------------------------


def test_two_foes_with_one_name_show_their_own_hp() -> None:
    foes = [fighter("wolf#1", "Wolf", "enemy", hp=30), fighter("wolf#2", "Wolf", "enemy", hp=10)]
    choices = [
        tagged(0, "Attack Wolf", "attack", "Attack", "Wolf", target_id="wolf#1"),
        tagged(1, "Attack Wolf", "attack", "Attack", "Wolf", target_id="wolf#2"),
    ]
    view = a_view(combatants=[fighter("hero", "Mira"), *foes], choices=choices)
    with term(rows=40, columns=120) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, view, Picks())
        screen.aiming = "attack"
        targets = [
            line
            for line in shown(screen).split("\n")
            if ("Wolf" in line and "♥" in line and "1  " in line) or "2  Wolf" in line
        ]
    drawn = "\n".join(targets)
    assert "30/44" in drawn and "10/44" in drawn


def test_a_new_step_closes_the_target_step() -> None:
    with term(rows=40, columns=120) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), Picks())
        screen.aiming = "attack"
        screen.update_view(two_wolves(step=4))  # the same action, but a new turn
        assert screen.aiming is None


def test_long_target_names_keep_bars_aligned() -> None:
    foes = [fighter("a", "Ancient Drake Matriarch", "enemy"), fighter("b", "Imp", "enemy")]
    choices = [
        tagged(0, "Attack A", "attack", "Attack", "Ancient Drake Matriarch", target_id="a"),
        tagged(1, "Attack B", "attack", "Attack", "Imp", target_id="b"),
    ]
    view = a_view(combatants=[fighter("hero", "Mira"), *foes], choices=choices)
    with term(rows=40, columns=120) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, view, Picks())
        screen.aiming = "attack"
        drawn = shown(screen).split("\n")
        top = next(i for i, line in enumerate(drawn) if "whom?" in line)
        rows = drawn[top + 1 : top + 3]  # the two target rows
    hearts = {row.index("♥") for row in rows}
    assert len(rows) == 2 and len(hearts) == 1  # one column for the bars


def test_a_fallen_target_says_so() -> None:
    party = [fighter("hero", "Mira"), fighter("hal", "Hal", alive=False, hp=0)]
    foes = [fighter("wolf#1", "Wolf A", "enemy")]
    choices = [
        tagged(
            0, "Raise on Hal", "ability:raise", "Raise", "Hal", target_id="hal", group="abilities"
        ),
        tagged(
            1,
            "Raise on Mira",
            "ability:raise",
            "Raise",
            "Mira",
            target_id="hero",
            group="abilities",
        ),
    ]
    view = a_view(combatants=[*party, *foes], choices=choices)
    with term(rows=40, columns=120) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, view, Picks())
        screen.tab, screen.aiming = "abilities", "ability:raise"
        hal = next(line for line in shown(screen).split("\n") if "1  Hal" in line)
    assert "fallen" in hal


async def test_one_target_kinds_act_at_once() -> None:
    choices = [
        tagged(0, "Rally → all allies", "ability:rally", "Rally", "all allies", group="abilities"),
        tagged(1, "Guard", "ability:guard", "Guard", "Mira", target_id="hero", group="abilities"),
        tagged(2, "Wild shot", "ability:shot", "Wild shot", "", group="abilities"),
    ]
    picks = Picks()
    with term(rows=40, columns=120) as (io, pipe, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(choices=choices), picks)
        screen.tab = "abilities"
        task = asyncio.create_task(screen.run())
        for i, digit in enumerate("123"):
            await press(screen, pipe, digit)
            assert picks.made[-1] == (i, 3) and "whom?" not in shown(screen)
            screen.update_view(two_wolves(choices=choices))
        screen.close()
        await task


def test_a_digit_while_waiting_moves_nothing() -> None:
    with term(rows=40, columns=120) as (io, _, _, _):
        screen = FightScreen(io, PLAIN, two_wolves(), Picks())
        screen.waiting = True
        kb = __import__("prompt_toolkit.key_binding", fromlist=["KeyBindings"]).KeyBindings()
        screen.bind(kb)
        handler = next(b.handler for b in kb.bindings if b.keys == ("2",))
        handler(None)
        assert screen.cursor == 0 and screen.aiming is None


def test_double_width_names_keep_bars_aligned() -> None:
    view = a_view(
        combatants=[
            fighter("hero", "Mira"),
            fighter("x", "龍龍龍龍龍龍龍龍", "enemy"),
            fighter("y", "Imp", "enemy"),
        ]
    )
    lines, _ = render_side(view, "enemy", THEME)
    hearts = {
        line.cell_len - len(line.plain[line.plain.index("♥") :])
        for line in lines
        if "♥" in line.plain
    }
    assert len(hearts) == 1  # the HP bars start in one column
