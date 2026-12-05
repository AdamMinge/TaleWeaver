"""The inline level-up screen: pure renderers, then keys through the pipe."""

from typing import Any

from taleweaver_client.term.frame import CHOSEN
from taleweaver_client.term.screens.levelup import (
    LEAVE_FIRST,
    LevelUpScreen,
    render_points,
    render_section,
)
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import LevelRow, LevelUpIntent, LevelUpView
from term_helpers import DOWN, ENTER, ESC, TAB, term
from term_screen_helpers import Running, Sent, drawn

THEME = Theme(DARK, color=False)
ARROW = chr(0x2192)


def lrow(  # noqa: PLR0917 - a row's whole shape
    id: str, name: str, value: int, staged: int = 0, can_add: bool = True, note: str = ""
) -> LevelRow:
    return LevelRow(id=id, name=name, value=value, staged=staged, can_add=can_add, note=note)


def a_view(**kw: Any) -> LevelUpView:
    base: dict[str, Any] = {
        "member": "hero",
        "members": [("hero", "Mira"), ("haske", "Haske")],
        "level": 2,
        "xp": "10/200",
        "attribute_points": 2,
        "skill_points": 1,
        "ability_picks": 1,
        "attributes": [lrow("might", "Might", 4), lrow("agility", "Agility", 3)],
        "skills": [lrow("melee", "Melee", 2)],
        "abilities": [lrow("cleave", "Cleave", 0, note="2 MP")],
        "raises": {},
        "ranks": {},
        "learn": [],
        "preview": [],
        "problem": "",
        "done": "",
    }
    return LevelUpView.model_validate(base | kw)


def plain(rows: list[Any]) -> list[str]:
    return [r.plain for r in rows]


def test_section_rows() -> None:
    rows = [
        lrow("might", "Might", 4, staged=2),
        lrow("wits", "Wits", 10, can_add=False, note="max"),
    ]
    text = plain(render_section(rows, 1, True, THEME))
    assert text[0].startswith("  Might") and "4" in text[0] and "+2" in text[0]
    assert text[1].startswith(f"{CHOSEN} Wits") and "max" in text[1]


def test_points_preview_and_problem() -> None:
    shown = "\n".join(plain(render_points(a_view(preview=[("Max hp", f"44 {ARROW} 48")]), THEME)))
    assert "XP" in shown and "10/200" in shown
    assert "● 2 attribute" in shown and "● 1 skill" in shown and "● 1 ability" in shown
    assert f"Max hp  44 {ARROW} 48" in shown
    problem = "\n".join(level_lines(a_view(problem="no attribute points left"), 24))
    assert "no attribute points left" in problem
    done = "\n".join(level_lines(a_view(done=f"Mira: Might 4{ARROW}5."), 24))
    assert "Mira: Might" in done


async def test_plus_minus_tab_and_save_send_the_plan() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = LevelUpScreen(io, THEME, a_view(), sent)
        async with Running(screen, pipe) as press:
            await press("+")
            assert sent[-1] == LevelUpIntent(member="hero", action="look", raises={"might": 1})
            screen.update_view(a_view(raises={"might": 1}, attribute_points=1))
            await press(TAB + ENTER)
            assert sent[-1].ranks == {"melee": 1} and sent[-1].raises == {"might": 1}
            screen.update_view(a_view(raises={"might": 1}, ranks={"melee": 1}))
            await press(TAB + "+")
            assert sent[-1].learn == ["cleave"]
            screen.update_view(a_view(raises={"might": 1}, ranks={"melee": 1}, learn=["cleave"]))
            await press("-")
            assert sent[-1].learn == []
            screen.update_view(a_view(raises={"might": 1}, ranks={"melee": 1}))
            await press("s")
            assert sent[-1].action == "save" and sent[-1].raises == {"might": 1}


async def test_a_row_that_cannot_grow_says_why() -> None:
    sent = Sent()
    view = a_view(attributes=[lrow("might", "Might", 10, can_add=False, note="max")])
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = LevelUpScreen(io, THEME, view, sent)
        async with Running(screen, pipe) as press:
            await press("+")
            assert len(sent) == 0 and "max" in drawn(screen)


async def test_escape_asks_first_with_choices() -> None:
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = LevelUpScreen(io, THEME, a_view(raises={"might": 1}), Sent())
        running = Running(screen, pipe)
        async with running as press:
            await press(ESC)
            assert not running.closed and LEAVE_FIRST in drawn(screen)
            await press(ESC)
            assert running.closed


async def test_member_switch_clears_the_plan() -> None:
    sent = Sent()
    with term(rows=30, columns=100) as (io, pipe, _, _):
        screen = LevelUpScreen(io, THEME, a_view(raises={"might": 1}), sent)
        async with Running(screen, pipe) as press:
            await press("]")
    assert sent[-1] == LevelUpIntent(member="haske", action="look")


async def test_a_long_section_follows_the_cursor() -> None:
    skills = [lrow(f"s{i:03}", f"Skill {i:03}", 0) for i in range(150)]
    with term(rows=24, columns=80) as (io, pipe, _, _):
        screen = LevelUpScreen(io, THEME, a_view(skills=skills), Sent())
        async with Running(screen, pipe) as press:
            await press(TAB + DOWN * 60)
            shown = drawn(screen, rows=24, columns=80)
    assert "Skill 060" in shown and "Skill 000" not in shown
    assert len(shown.rstrip("\n").split("\n")) <= 23


async def test_the_last_section_keeps_its_cursor_in_view() -> None:
    abilities = [lrow(f"a{i:02}", f"Ability {i:02}", 0) for i in range(40)]
    with term(rows=24, columns=80) as (io, pipe, _, _):
        screen = LevelUpScreen(io, THEME, a_view(abilities=abilities), Sent())
        async with Running(screen, pipe) as press:
            await press(TAB + TAB + "\x1b[A")  # Abilities, then up: the last one
            shown = drawn(screen, rows=24, columns=80)
    assert "Ability 39" in shown
    assert len(shown.rstrip("\n").split("\n")) <= 23


# --- the framed look (plan 12) ---------------------------------------------------------------


def level_lines(view: LevelUpView, rows: int, columns: int = 80) -> list[str]:
    with term(rows=rows, columns=columns) as (io, _, _, _):
        screen = LevelUpScreen(io, THEME, view, Sent())
        return "".join(p for _, p, *_ in screen.render(rows, columns)).rstrip("\n").split("\n")


def test_levelup_draws_framed_sections() -> None:
    lines = level_lines(
        a_view(
            raises={"might": 1},
            attributes=[lrow("might", "Might", 4, staged=1), lrow("agility", "Agility", 3)],
        ),
        24,
    )
    assert lines[0].startswith("╭─ LEVEL UP") and "Mira · Level 2" in lines[0]
    joined = "\n".join(lines)
    assert "XP" in joined and "▰" in joined and "● 2 attribute" in joined and "● 1 skill" in joined
    assert any("╭─ ATTRIBUTES" in line and "╭─ SKILLS" in line for line in lines)
    assert any("╭─ ABILITIES" in line for line in lines)
    assert f"{CHOSEN} Might" in joined and "+1" in joined
    assert all(len(line) <= 80 for line in lines) and len(lines) <= 23


def test_levelup_goes_compact_when_short() -> None:
    many = [lrow(f"s{i}", f"Skill {i}", 1) for i in range(12)]
    lines = level_lines(a_view(skills=many), 12)
    joined = "\n".join(lines)
    assert "━ LEVEL UP" in joined and "╭" not in joined and len(lines) <= 11
    assert f"{CHOSEN} Might" in joined


def test_untrained_skills_show_their_zero() -> None:
    rows = [lrow("melee", "Melee", 2), lrow("archery", "Archery", 0, staged=1)]
    text = plain(render_section(rows, 1, True, THEME))
    assert text[0].startswith("  Melee") and text[0].rstrip().endswith("2")
    assert " 0  +1" in text[1]
    abilities = plain(
        render_section([lrow("cleave", "Cleave", 0, note="2 MP")], 0, True, THEME, numbered=False)
    )
    assert " 0" not in abilities[0]


def test_every_attribute_stays_beside_a_long_skill_list() -> None:
    attrs = [lrow(a.lower(), a, 3) for a in ("Might", "Agility", "Wits", "Spirit", "Presence")]
    skills = [lrow(f"s{i}", f"Skill {i}", 1) for i in range(20)]
    lines = level_lines(a_view(attributes=attrs, skills=skills), 24)
    joined = "\n".join(lines)
    assert all(a in joined for a in ("Might", "Agility", "Wits", "Spirit", "Presence"))
    bottoms = [line for line in lines if line.startswith("╰") and line.count("╰") == 2]
    assert bottoms  # the two boxes end on the same line
