"""The loot screen: what a won fight dropped (already in the bag), and the coin."""

from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import LootView

from ..frame import Block, fit, keys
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
        return "VICTORY"

    def hint(self) -> Text:
        return keys([("⏎", "continue"), ("g", "gear")], self._theme)

    def body(self, room: int, columns: int) -> list[Text]:
        lines = []
        if self.view.coins:
            coin = f"+ {self.view.coins} {self.view.currency}"
            lines.append(Text(coin, style=self.style("gold")))
        for item in self.view.items:
            name = item.name + (f" {TIMES}{item.count}" if item.count > 1 else "")
            lines.append(
                Text("+ ", style=self.style("good")).append(name, style=self.style("heading"))
            )
            width = max((len(label) for label, _ in item.rows), default=0)
            lines += [
                Text(f"    {label.ljust(width)}  {value}", style=self.style("dim"))
                for label, value in item.rows
            ]
        block = Block(self.title(), self.style("frame_loot"), lines, minimum=1)
        return fit([block], room, columns, self._theme)

    def bind(self, kb: KeyBindings) -> None:
        @kb.add("enter")
        @kb.add("escape")
        def _close(event: KeyPressEvent) -> None:
            self.close(None)

        @kb.add("g")
        def _gear(event: KeyPressEvent) -> None:
            self.close("gear")
