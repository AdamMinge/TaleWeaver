"""The camp screen: the party at a glance; it hands back gear, level up or rest for play to
act on (screens never open screens)."""

from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import CampView

from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen

Choice = tuple[str, str] | None  # ("gear" | "levelup", member id), ("rest", ""), or None


class CampScreen(InlineScreen):
    kind: ClassVar[str] = "camp"

    def __init__(self, io: TermIO, theme: Theme, view: CampView) -> None:
        super().__init__(io, theme)
        self.view: CampView = view
        self.cursor = 0

    def title(self) -> str:
        where = " · ".join(p for p in (self.view.when, self.view.place) if p)
        return f"Camp · {where}" if where else "Camp"

    def hint(self) -> str:
        return "↑↓ member · g gear · l level up · r rest · Esc close"

    def body(self, room: int, columns: int) -> list[Text]:
        members = self.view.members
        width = max((len(m.name) for m in members), default=0)
        out = []
        for i, m in enumerate(members):
            row = Text(f"{m.name.ljust(width)}  L{m.level}  HP {m.hp}  MP {m.mp}  XP {m.xp}")
            if m.points:
                row.append(f"  {m.points} points", style=self.style("good"))
            if m.down:
                row.append("  down", style=self.style("error"))
            if i == self.cursor:
                row.stylize("reverse")
            out.append(row)
        if self.view.usable:
            out.append(Text(f"Usable: {', '.join(self.view.usable)}", style=self.style("dim")))
        return out

    def bind(self, kb: KeyBindings) -> None:
        def move(step: int) -> None:
            if self.view.members:
                self.cursor = (self.cursor + step) % len(self.view.members)

        @kb.add("up")
        def _up(event: KeyPressEvent) -> None:
            move(-1)

        @kb.add("down")
        def _down(event: KeyPressEvent) -> None:
            move(1)

        for key, what in (("g", "gear"), ("l", "levelup"), ("r", "rest")):

            @kb.add(key)
            def _choose(event: KeyPressEvent, what: str = what) -> None:
                if self.waiting:
                    return
                if what == "rest":
                    self.close(("rest", ""))
                elif self.view.members:
                    self.close((what, self.view.members[self.cursor].id))

        @kb.add("escape")
        def _close(event: KeyPressEvent) -> None:
            self.close(None)
