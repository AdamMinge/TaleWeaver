"""The gear screen: pure renderers, then keys through Textual's pilot."""

from typing import Any

from taleweaver_client.ui.gear import GearScreen, render_bag, render_card, render_worn
from taleweaver_protocol import GearIntent, GearLine, GearView, WornLine
from textual.app import App
from textual.screen import Screen
from textual.widgets import Static

ARROW = "→"


def worn(slot: str, label: str, item: str = "", name: str = "—", **kw: Any) -> WornLine:
    return WornLine(
        slot=slot,
        label=label,
        item=item,
        name=name,
        about=kw.get("about", []),
        compare=kw.get("compare", []),
    )


def carried(item: str, name: str, count: int, action: str, note: str = "", **kw: Any) -> GearLine:
    return GearLine(
        item=item,
        name=name,
        count=count,
        action=action,
        note=note,  # type: ignore[arg-type]
        about=kw.get("about", []),
        compare=kw.get("compare", []),
    )


def a_view(**kw: Any) -> GearView:
    base: dict[str, Any] = {
        "member": "hero",
        "members": [("hero", "Mira"), ("haske", "Haske")],
        "worn": [
            worn(
                "main_hand",
                "Main hand",
                "sword",
                "Sword",
                compare=[("Attack", f"slash 4 {ARROW} —")],
            ),
            worn("off_hand", "Off hand"),
            worn("armor", "Armor"),
            worn("accessory", "Accessory"),
        ],
        "bag": [
            carried("axe", "Axe", 1, "wear", compare=[("Attack", f"slash 4 {ARROW} slash 6")]),
            carried("bomb", "Bomb", 1, "", "only in a fight"),
            carried("potion", "Potion", 2, "drink", about=[("Use", "heal 10")]),
        ],
        "stats": [("Attack", "slash 4"), ("Max hp", "44")],
        "hp": "30/44",
        "mp": "11/11",
        "done": "",
    }
    return GearView.model_validate(base | kw)


# --- pure renderers ---------------------------------------------------------------


def test_worn_and_bag_rows() -> None:
    view = a_view()
    worn_text = render_worn(view.worn, cursor=0, focused=True).plain.splitlines()
    assert worn_text[0].startswith("Main hand") and "Sword" in worn_text[0]
    assert worn_text[1].startswith("Off hand") and "—" in worn_text[1]
    bag = render_bag(view.bag, cursor=1, focused=False).plain.splitlines()
    assert bag[0].startswith("Axe") and "wear" in bag[0]
    assert "only in a fight" in bag[1] and f"{chr(0xD7)}2" in bag[2] and "drink" in bag[2]
    assert "(nothing)" in render_bag([], cursor=0, focused=True).plain


def test_card_names_what_the_change_does() -> None:
    view = a_view()
    off = render_card(view.worn[0], "worn").plain
    assert off.startswith("Sword") and "If taken off:" in off and f"slash 4 {ARROW}" in off
    on = render_card(view.bag[0], "bag").plain
    assert "If worn:" in on and f"slash 4 {ARROW} slash 6" in on
    assert "Use  heal 10" in render_card(view.bag[2], "bag").plain


# --- the screen, with keys -------------------------------------------------------


class Host(App[None]):
    def __init__(self, first: Screen[None]) -> None:
        super().__init__()
        self.first = first

    def on_mount(self) -> None:
        self.push_screen(self.first)


def gear_host(view: GearView) -> tuple[Host, GearScreen, list[GearIntent]]:
    sent: list[GearIntent] = []

    async def send(intent: GearIntent) -> None:
        sent.append(intent)

    screen = GearScreen(view, send)
    return Host(screen), screen, sent


async def test_enter_acts_per_row_and_column() -> None:
    app, screen, sent = gear_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("enter")  # the sword, worn: take it off
        await pilot.pause()
        assert sent[-1] == GearIntent(member="hero", action="take_off", slot="main_hand")
        screen.update_view(a_view())
        await pilot.press("down", "enter")  # an empty slot: nothing to do
        await pilot.pause()
        assert len(sent) == 1
        await pilot.press("tab", "enter")  # the axe: wear it
        await pilot.pause()
        assert sent[-1] == GearIntent(member="hero", action="wear", item="axe")
        screen.update_view(a_view())
        await pilot.press("down", "enter")  # the bomb: only in a fight
        await pilot.pause()
        assert len(sent) == 2
        assert "only in a fight" in str(screen.query_one("#notice", Static).render())
        await pilot.press("down", "enter")  # the potion: drink it
        await pilot.pause()
        assert sent[-1] == GearIntent(member="hero", action="use", item="potion")


async def test_member_keys_send_looks() -> None:
    app, screen, sent = gear_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert sent[-1] == GearIntent(member="haske", action="look")
        screen.update_view(a_view(member="haske"))
        await pilot.press("left_square_bracket")
        await pilot.pause()
        assert sent[-1] == GearIntent(member="hero", action="look")


async def test_waiting_ignores_keys_and_escape_closes() -> None:
    app, screen, sent = gear_host(a_view())
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("enter", "enter", "right_square_bracket")
        await pilot.pause()
        assert len(sent) == 1
        screen.show_error("Mira is too hurt for that change of gear")
        await pilot.pause()
        assert "too hurt" in str(screen.query_one("#notice", Static).render())
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not screen
