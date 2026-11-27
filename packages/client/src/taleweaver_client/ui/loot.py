"""The loot screen: what a won fight dropped (already in the bag), and the coin."""

from typing import ClassVar

from rich.text import Text
from taleweaver_protocol import LootView
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from .fight import CONTINUE


def render_loot(view: LootView) -> Text:
    text = Text("Loot", style="bold reverse")
    if view.coins:
        text.append(f"\n+{view.coins} {view.currency}", style="yellow")
    for item in view.items:
        name = item.name + (f" \u00d7{item.count}" if item.count > 1 else "")
        text.append(f"\n\n{name}", style="bold")
        for label, value in item.rows:
            text.append(f"\n  {label}  {value}")
    text.append(f"\n\n{CONTINUE}", style="dim")
    return text


class LootScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("enter", "close", "Continue", show=False, priority=True),
        Binding("escape", "close", "Continue", show=False, priority=True),
    ]
    DEFAULT_CSS = """
    LootScreen { padding: 1 2; }
    """

    def __init__(self, view: LootView) -> None:
        super().__init__()
        self._view = view

    def compose(self) -> ComposeResult:
        with VerticalScroll():
            yield Static(render_loot(self._view), id="loot")

    def action_close(self) -> None:
        self.dismiss()
