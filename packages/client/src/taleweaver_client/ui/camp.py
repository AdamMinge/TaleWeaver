"""The camp screen: the party at a glance. It hands back a choice (gear, level up or rest)
for the play screen to act on: screens never open screens."""

from typing import ClassVar

from rich.text import Text
from taleweaver_protocol import CampView
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

HELP = "↑↓ member · g gear · l level up · r rest · Esc close"
Choice = tuple[str, str] | None  # ("gear" | "levelup", member id), ("rest", ""), or None


def render_camp(view: CampView, cursor: int) -> Text:
    where = " · ".join(p for p in (view.when, view.place) if p)
    text = Text(f"Camp · {where}", style="bold")
    width = max((len(m.name) for m in view.members), default=0)
    for i, m in enumerate(view.members):
        row = Text(f"\n{m.name.ljust(width)}  L{m.level}  HP {m.hp}  MP {m.mp}  XP {m.xp}")
        if m.points:
            row.append(f"  {m.points} points", style="bold green")
        if m.down:
            row.append("  down", style="red")
        if i == cursor:
            row.stylize("reverse", 1)
        text.append_text(row)
    if view.usable:
        text.append(f"\n\nUsable: {', '.join(view.usable)}", style="dim")
    return text


class CampScreen(Screen[Choice]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "move(-1)", "Up", show=False, priority=True),
        Binding("down", "move(1)", "Down", show=False, priority=True),
        Binding("g", "choose('gear')", "Gear", show=False, priority=True),
        Binding("l", "choose('levelup')", "Level up", show=False, priority=True),
        Binding("r", "choose('rest')", "Rest", show=False, priority=True),
        Binding("escape", "close", "Close", show=False, priority=True),
    ]
    DEFAULT_CSS = """
    CampScreen { padding: 1 2; }
    #help { height: 1; color: $text-muted; }
    """

    def __init__(self, view: CampView) -> None:
        super().__init__()
        self._view = view
        self._cursor = 0

    def compose(self) -> ComposeResult:
        with VerticalScroll():
            yield Static(render_camp(self._view, 0), id="camp")
        yield Static(HELP, id="help")

    def action_move(self, step: int) -> None:
        if self._view.members:
            self._cursor = (self._cursor + step) % len(self._view.members)
            self.query_one("#camp", Static).update(render_camp(self._view, self._cursor))

    def action_choose(self, what: str) -> None:
        if what == "rest":
            self.dismiss(("rest", ""))
        elif self._view.members:
            self.dismiss((what, self._view.members[self._cursor].id))

    def action_close(self) -> None:
        self.dismiss(None)
