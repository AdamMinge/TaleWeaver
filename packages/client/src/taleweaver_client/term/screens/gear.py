"""The gear screen: one member's worn slots beside the party's bag. Enter acts at once
(wear, drink or take off); the server answers with the new view and a story line."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import GearIntent, GearLine, GearView, WornLine

from ..frame import CHOSEN, Block, Row, fit, keys, ratio
from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen
from .card import item_card

TIMES = chr(0xD7)  # the multiplication sign
Column = Literal["worn", "bag"]
COLUMNS: tuple[Column, ...] = ("worn", "bag")
Send = Callable[[GearIntent], Awaitable[None]]


def _mark(here: bool, theme: Theme) -> Text:
    return Text(CHOSEN + " " if here else "  ", style=theme.style("chosen"))


ACTION_STYLE = {"drink": "good", "wear": "change"}


def render_worn(lines: list[WornLine], cursor: int, focused: bool, theme: Theme) -> list[Text]:
    width = max((len(line.label) for line in lines), default=0)
    rows = []
    for i, line in enumerate(lines):
        row = _mark(i == cursor and focused, theme)
        row.append(f"{line.label.ljust(width)}  ", style=theme.style("dim"))
        row.append(line.name, style=theme.style("heading") if line.item else theme.style("rule"))
        rows.append(row)
    return rows


def render_bag(lines: list[GearLine], cursor: int, focused: bool, theme: Theme) -> list[Text]:
    if not lines:
        return [Text("  (nothing)", style=theme.style("dim"))]

    def counted(line: GearLine) -> str:
        return f" {TIMES}{line.count}" if line.count > 1 else ""

    width = max(len(line.name + counted(line)) for line in lines)
    rows = []
    for i, line in enumerate(lines):
        here = i == cursor and focused
        row = _mark(here, theme).append(line.name, style=theme.style("heading") if here else "")
        row.append(counted(line), style=theme.style("dim"))
        row.append(" " * (width - len(line.name + counted(line))))
        if line.action:
            row.append(
                f"  {line.action}", style=theme.style(ACTION_STYLE.get(line.action, "change"))
            )
        if line.note:
            row.append(f"  {line.note}", style=f"italic {theme.style('dim')}".strip())
        rows.append(row)
    return rows


def render_card(line: WornLine | GearLine, column: Column, theme: Theme) -> list[Text]:
    if isinstance(line, WornLine) and not line.item:
        return [Text(f"{line.label}: nothing worn", style=theme.style("dim"))]
    return item_card(line.name, line.about, line.compare, theme)


class GearScreen(InlineScreen):
    kind: ClassVar[str] = "gear"

    def __init__(self, io: TermIO, theme: Theme, view: GearView, send: Send) -> None:
        super().__init__(io, theme)
        self.view: GearView = view
        self._send = send
        self.column: Column = "worn"
        self.cursor: dict[Column, int] = {"worn": 0, "bag": 0}
        self._tasks: set[asyncio.Future[Any]] = set()

    def update_view(self, view: GearView) -> None:
        held = {c: self._key_at(c) for c in COLUMNS}
        super().update_view(view)
        for column in COLUMNS:
            ids = [self._key(line) for line in self._lines(column)]
            key = held[column]
            if key in ids:
                self.cursor[column] = ids.index(key)
            else:
                self.cursor[column] = min(self.cursor[column], max(len(ids) - 1, 0))

    def resync(self) -> None:
        self.waiting = False
        self._intent("look")

    def _lines(self, column: Column) -> list[WornLine] | list[GearLine]:
        return self.view.worn if column == "worn" else self.view.bag

    @staticmethod
    def _key(line: WornLine | GearLine) -> str:
        return line.slot if isinstance(line, WornLine) else line.item

    def _key_at(self, column: Column) -> str | None:
        lines, i = self._lines(column), self.cursor[column]
        return self._key(lines[i]) if 0 <= i < len(lines) else None

    def _current(self) -> WornLine | GearLine | None:
        lines, i = self._lines(self.column), self.cursor[self.column]
        return lines[i] if 0 <= i < len(lines) else None

    def title(self) -> str:
        return "GEAR"

    def hint(self) -> Text:
        moves = [("↑↓", "choose"), ("←→", "worn/bag"), ("⏎", "wear/drink/take off")]
        return keys([*moves, ("[ ]", "member"), ("Esc", "close")], self._theme)

    def body(self, room: int, columns: int) -> list[Text]:
        view = self.view
        name = dict(view.members).get(view.member, view.member)
        title = Text("GEAR  ", style=self.style("frame_gear")).append(
            name, style=self.style("heading")
        )
        right = Text("[ ] member", style=self.style("dim")) if len(view.members) > 1 else None
        stats = self._stats(columns - 4)  # the header keeps every stat (none cut off)
        worn = render_worn(view.worn, self.cursor["worn"], self.column == "worn", self._theme)
        bag = render_bag(view.bag, self.cursor["bag"], self.column == "bag", self._theme)
        rows: list[Row] = [
            Block(title, self.style("frame_gear"), stats, right=right, minimum=len(stats)),
            (
                Block(
                    "WORN", self.style("frame_worn"), worn, cursor=self.cursor["worn"], minimum=3
                ),
                Block("BAG", self.style("frame_bag"), bag, cursor=self.cursor["bag"], minimum=3),
            ),
        ]
        line = self._current()
        if line is not None:
            heading = "IF TAKEN OFF" if self.column == "worn" else "IF WORN"
            card = render_card(line, self.column, self._theme)
            rows.append(Block(heading, self.style("frame_card"), card, minimum=1, rank=-1))
        if view.done:
            rows.append(Text(view.done, style=self.style("good")))
        return fit(rows, room, columns, self._theme)

    def _stats(self, width: int) -> list[Text]:
        """HP, MP and every stat, wrapped to the width (none is cut off)."""
        view = self.view
        hp = ratio(view.hp)
        line = Text("♥ ", style=self._theme.hp_style(*hp) if hp else "")
        line.append(
            view.hp,
            style=f"bold {self._theme.hp_style(*hp)}".strip() if hp and self._theme.color else "",
        )
        line.append("   ◆ ", style=self.style("mp")).append(view.mp, style=self.style("mp"))
        lines = [line]
        for label, value in view.stats:
            part = Text(f"{label} ", style=self.style("dim")).append(
                value, style=self.style("heading")
            )
            if lines[-1].cell_len + 3 + part.cell_len > width:
                lines.append(part)
            else:
                lines[-1].append("   ").append_text(part)
        return lines

    def _intent(self, action: Literal["look", "wear", "take_off", "use"], **fields: str) -> None:
        if self.waiting:
            return
        member = fields.pop("member", self.view.member)
        self.set_waiting("…")
        task = asyncio.ensure_future(self._send(GearIntent(member=member, action=action, **fields)))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def bind(self, kb: KeyBindings) -> None:
        def move(step: int) -> None:
            lines = self._lines(self.column)
            if lines:
                self.cursor[self.column] = (self.cursor[self.column] + step) % len(lines)

        @kb.add("up")
        def _up(event: KeyPressEvent) -> None:
            move(-1)

        @kb.add("down")
        def _down(event: KeyPressEvent) -> None:
            move(1)

        @kb.add("left")
        @kb.add("right")
        @kb.add("tab")
        def _switch(event: KeyPressEvent) -> None:
            self.column = "bag" if self.column == "worn" else "worn"

        @kb.add("enter")
        def _act(event: KeyPressEvent) -> None:
            line = self._current()
            if isinstance(line, WornLine):
                if line.item:
                    self._intent("take_off", slot=line.slot)
            elif isinstance(line, GearLine):
                if line.action == "wear":
                    self._intent("wear", item=line.item)
                elif line.action == "drink":
                    self._intent("use", item=line.item)
                elif line.note and not self.waiting:
                    self.notice = line.note

        def member(step: int) -> None:
            ids = [id for id, _ in self.view.members]
            if len(ids) < 2:  # noqa: PLR2004 - someone else to look at
                return
            here = ids.index(self.view.member) if self.view.member in ids else 0
            self._intent("look", member=ids[(here + step) % len(ids)])

        @kb.add("[")
        def _previous(event: KeyPressEvent) -> None:
            member(-1)

        @kb.add("]")
        def _next(event: KeyPressEvent) -> None:
            member(1)

        @kb.add("escape")
        def _close(event: KeyPressEvent) -> None:
            self.close(None)
