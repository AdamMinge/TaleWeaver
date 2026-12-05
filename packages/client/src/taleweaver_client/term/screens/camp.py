"""The camp screen: the party at a glance; it hands back gear, level up or rest for play to
act on (screens never open screens)."""

from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import CampMember, CampView

from ..frame import Block, bar, fit, keys, ratio
from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen

NAME = 10  # a member's name column: longer names are cut so the bars fit
Choice = tuple[str, str] | None  # ("gear" | "levelup", member id), ("rest", ""), or None


class CampScreen(InlineScreen):
    kind: ClassVar[str] = "camp"

    def __init__(self, io: TermIO, theme: Theme, view: CampView) -> None:
        super().__init__(io, theme)
        self.view: CampView = view
        self.cursor = 0

    def title(self) -> str:
        return "CAMP"

    def hint(self) -> Text:
        pairs = [("↑↓", "member"), ("g", "gear"), ("l", "level up"), ("r", "rest")]
        return keys([*pairs, ("Esc", "close")], self._theme)

    def _member(self, m: CampMember, here: bool, width: int) -> Text:
        """The member's row (name, level, HP, MP and XP bars, points), fitting 80 columns
        (names over NAME cells are cut); a fallen member lines up with the rest."""
        theme = self._theme
        name = Text(m.name)
        name.truncate(width, pad=True)
        if m.down:
            row = Text("✝ ", style=theme.style("dim")).append_text(name)
            row.stylize(theme.style("dim"))
            return row.append(f"  L{m.level}  down", style=theme.style("dim"))
        row = self.mark(here)
        name.stylize(theme.style("heading"))
        row.append_text(name).append(f"  L{m.level}  ", style=theme.style("dim"))
        for glyph, value, width_of, style in (
            ("♥", m.hp, 6, None),
            ("◆", m.mp, 3, theme.style("mp")),
            ("XP", m.xp, 4, theme.style("status_effect")),
        ):
            pair = ratio(value)
            shade = style if style is not None else (theme.hp_style(*pair) if pair else "")
            row.append(f"{glyph} ", style=shade)
            if pair and pair[1] > 0:
                row.append_text(bar(*pair, width_of, shade, theme.style("rule")))
            row.append(f" {value}  ", style=shade)
        if m.points:
            row.append(f"● {m.points} points", style=theme.style("gold"))
        return row

    def body(self, room: int, columns: int) -> list[Text]:
        members = self.view.members
        width = min(max((len(m.name) for m in members), default=0), NAME)
        lines = [self._member(m, i == self.cursor, width) for i, m in enumerate(members)]
        if self.view.usable:
            lines.append(Text(f"Usable: {', '.join(self.view.usable)}", style=self.style("dim")))
        where = " · ".join(p for p in (self.view.when, self.view.place) if p)
        right = Text(where, style=self.style("dim")) if where else None
        block = Block(
            self.title(), self.style("frame_camp"), lines, right=right, cursor=self.cursor
        )
        return fit([block], room, columns, self._theme)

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
