"""The loot screen: what a won fight dropped (already in the bag), and the coin."""

from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import LootView

from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen

TIMES = chr(0xD7)


class LootScreen(InlineScreen):
    kind: ClassVar[str] = "loot"

    def __init__(self, io: TermIO, theme: Theme, view: LootView) -> None:
        super().__init__(io, theme)
        self.view: LootView = view

    def title(self) -> str:
        return "Loot"

    def hint(self) -> str:
        return "Enter continue · g gear"

    def body(self, room: int, columns: int) -> list[Text]:
        out = []
        if self.view.coins:
            out.append(Text(f"+{self.view.coins} {self.view.currency}", style=self.style("gold")))
        for item in self.view.items:
            name = item.name + (f" {TIMES}{item.count}" if item.count > 1 else "")
            out.append(Text(name, style="bold"))
            out += [Text(f"  {label}  {value}") for label, value in item.rows]
        return out

    def bind(self, kb: KeyBindings) -> None:
        @kb.add("enter")
        @kb.add("escape")
        def _close(event: KeyPressEvent) -> None:
            self.close(None)

        @kb.add("g")
        def _gear(event: KeyPressEvent) -> None:
            self.close("gear")
