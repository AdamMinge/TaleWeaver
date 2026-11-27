"""The level-up and camp screens: pure renderers, then keys through Textual's pilot."""

from typing import Any

from taleweaver_client.ui.camp import CampScreen, render_camp
from taleweaver_client.ui.levelup import LEAVE_FIRST, LevelUpScreen, render_points, render_section
from taleweaver_protocol import CampMember, CampView, LevelRow, LevelUpIntent, LevelUpView
from textual.app import App
from textual.screen import Screen
from textual.widgets import Static

ARROW = "→"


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


def test_section_rows() -> None:
    rows = [
        lrow("might", "Might", 4, staged=2),
        lrow("wits", "Wits", 10, can_add=False, note="max"),
    ]
    text = render_section("Attributes", rows, cursor=1, focused=True).plain.splitlines()
    assert text[0] == "Attributes"
    assert text[1].startswith("Might") and "4" in text[1] and "+2" in text[1]
    assert text[2].startswith("Wits") and "max" in text[2]


def test_points_preview_and_problem() -> None:
    plain = render_points(a_view(preview=[("Max hp", f"44 {ARROW} 48")])).plain
    assert "Level 2 · XP 10/200" in plain and "2 attribute · 1 skill · 1 ability" in plain
    assert f"Max hp  44 {ARROW} 48" in plain
    assert (
        "no attribute points left"
        in render_points(a_view(problem="no attribute points left")).plain
    )
    assert "Mira: Might" in render_points(a_view(done="Mira: Might 4→5.")).plain


class Host(App[None]):
    def __init__(self, first: Screen[Any]) -> None:
        super().__init__()
        self.first = first
        self.results: list[Any] = []

    def on_mount(self) -> None:
        self.push_screen(self.first, self.results.append)


def level_host(view: LevelUpView) -> tuple[Host, LevelUpScreen, list[LevelUpIntent]]:
    sent: list[LevelUpIntent] = []

    async def send(intent: LevelUpIntent) -> None:
        sent.append(intent)

    screen = LevelUpScreen(view, send)
    return Host(screen), screen, sent


async def test_plus_minus_tab_and_save_send_the_plan() -> None:
    app, screen, sent = level_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("plus")
        await pilot.pause()
        assert sent[-1] == LevelUpIntent(member="hero", action="look", raises={"might": 1})
        screen.update_view(a_view(raises={"might": 1}, attribute_points=1))
        await pilot.press("tab", "enter")
        await pilot.pause()
        assert sent[-1].ranks == {"melee": 1} and sent[-1].raises == {"might": 1}
        screen.update_view(a_view(raises={"might": 1}, ranks={"melee": 1}))
        await pilot.press("tab", "plus")
        await pilot.pause()
        assert sent[-1].learn == ["cleave"]
        screen.update_view(a_view(raises={"might": 1}, ranks={"melee": 1}, learn=["cleave"]))
        await pilot.press("minus")
        await pilot.pause()
        assert sent[-1].learn == []
        screen.update_view(a_view(raises={"might": 1}, ranks={"melee": 1}))
        await pilot.press("s")
        await pilot.pause()
        assert sent[-1].action == "save" and sent[-1].raises == {"might": 1}


async def test_a_row_that_cannot_grow_says_why() -> None:
    view = a_view(attributes=[lrow("might", "Might", 10, can_add=False, note="max")])
    app, screen, sent = level_host(view)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("plus")
        await pilot.pause()
        assert sent == [] and "max" in str(screen.query_one("#notice", Static).render())


async def test_escape_asks_first_with_choices() -> None:
    app, screen, _ = level_host(a_view(raises={"might": 1}))
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen and LEAVE_FIRST in str(
            screen.query_one("#notice", Static).render()
        )
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not screen


async def test_member_switch_clears_the_plan() -> None:
    app, _, sent = level_host(a_view(raises={"might": 1}))
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("right_square_bracket")
        await pilot.pause()
    assert sent[-1] == LevelUpIntent(member="haske", action="look")


# --- the camp -----------------------------------------------------------------------


def a_camp() -> CampView:
    return CampView(
        members=[
            CampMember(
                id="hero",
                name="Mira",
                level=2,
                hp="30/44",
                mp="11/11",
                xp="10/200",
                points=3,
                down=False,
            ),
            CampMember(
                id="haske",
                name="Haske",
                level=1,
                hp="0/20",
                mp="0/0",
                xp="0/100",
                points=0,
                down=True,
            ),
        ],
        when="Day 3, 18:00",
        place="Wendt",
        usable=[f"Potion {chr(0xD7)}2"],
    )


def test_camp_rows() -> None:
    plain = render_camp(a_camp(), cursor=0).plain
    assert "Day 3, 18:00 · Wendt" in plain
    assert "Mira" in plain and "L2" in plain and "HP 30/44" in plain and "3 points" in plain
    assert "Haske" in plain and "down" in plain and "Usable: Potion" in plain


async def test_camp_keys_dismiss_with_choices() -> None:
    for keys, expected in (
        (("g",), ("gear", "hero")),
        (("down", "l"), ("levelup", "haske")),
        (("r",), ("rest", "")),
        (("escape",), None),
    ):
        app = Host(CampScreen(a_camp()))
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press(*keys)
            await pilot.pause()
        assert app.results == [expected], keys


async def test_a_long_section_follows_the_cursor() -> None:
    skills = [lrow(f"s{i:03}", f"Skill {i:03}", 0) for i in range(150)]
    app, screen, _ = level_host(a_view(skills=skills))
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        for _ in range(60):
            await pilot.press("down")
        await pilot.pause()
        box = screen.query_one("#skills-box")
        line = 61  # the title, then 60 rows down
        assert box.scroll_y <= line < box.scroll_y + box.size.height, (box.scroll_y, box.size)
