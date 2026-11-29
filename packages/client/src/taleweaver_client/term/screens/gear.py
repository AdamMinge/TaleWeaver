"""The gear screen: one member's worn slots beside the party's bag. Enter acts at once
(wear, drink or take off); the server answers with the new view and a story line."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import GearIntent, GearLine, GearView, WornLine

from ..io import TermIO
from ..theme import Theme
from .base import WIDE, InlineScreen, beside, windowed
from .card import item_card

TIMES = chr(0xD7)  # the multiplication sign
Column = Literal["worn", "bag"]
COLUMNS: tuple[Column, ...] = ("worn", "bag")
Send = Callable[[GearIntent], Awaitable[None]]


def _cursor(row: Text, here: bool, focused: bool) -> Text:
    if here:
        row.stylize("reverse" if focused else "bold")
    return row


def render_worn(lines: list[WornLine], cursor: int, focused: bool, theme: Theme) -> list[Text]:
    width = max((len(line.label) for line in lines), default=0)
    rows = []
    for i, line in enumerate(lines):
        row = Text(f"{line.label.ljust(width)}  ")
        row.append(line.name, style="" if line.item else theme.style("dim"))
        rows.append(_cursor(row, i == cursor, focused))
    return rows


def render_bag(lines: list[GearLine], cursor: int, focused: bool, theme: Theme) -> list[Text]:
    if not lines:
        return [Text("(nothing)", style=theme.style("dim"))]
    width = max(len(line.name) for line in lines)
    rows = []
    for i, line in enumerate(lines):
        row = Text(line.name.ljust(width))
        if line.count > 1:
            row.append(f" {TIMES}{line.count}")
        if line.action:
            row.append(f"  {line.action}", style=theme.style("change"))
        if line.note:
            row.append(f"  {line.note}", style=theme.style("dim"))
        rows.append(_cursor(row, i == cursor, focused))
    return rows


def render_card(line: WornLine | GearLine, column: Column, theme: Theme) -> list[Text]:
    if isinstance(line, WornLine) and not line.item:
        return [Text(f"{line.label}: nothing worn", style=theme.style("dim"))]
    heading = "If taken off:" if column == "worn" else "If worn:"
    return item_card(line.name, line.about, line.compare, heading, theme)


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
        name = dict(self.view.members).get(self.view.member, self.view.member)
        return f"Gear · {name}"

    def hint(self) -> str:
        return "↑↓ choose · ←→ worn/bag · Enter wear/drink/take off · [ ] member · Esc close"

    def body(self, room: int, columns: int) -> list[Text]:
        view = self.view
        stats = self._stats(columns)
        done = [Text(view.done, style=self.style("good"))] if view.done else []
        line = self._current()
        card = render_card(line, self.column, self._theme) if line is not None else []
        left = max(0, room - len(stats) - len(done))
        list_rows = max(
            2, min(left - min(len(card), left // 3), max(len(view.worn), len(view.bag)) + 1)
        )
        worn = render_worn(view.worn, self.cursor["worn"], self.column == "worn", self._theme)
        bag = render_bag(view.bag, self.cursor["bag"], self.column == "bag", self._theme)
        worn_block = [
            Text("Worn", style="bold"),
            *windowed(worn, self.cursor["worn"], list_rows - 1),
        ]
        bag_block = [Text("Bag", style="bold"), *windowed(bag, self.cursor["bag"], list_rows - 1)]
        if columns >= WIDE:
            listing = beside(worn_block, bag_block, columns)
        else:
            each = max(1, (list_rows - 2) // 2)
            listing = [
                worn_block[0],
                *worn_block[1 : 1 + each],
                bag_block[0],
                *bag_block[1 : 1 + each],
            ]
        card = card[: max(0, left - len(listing))]
        return [*stats, *listing, *card, *done]

    def _stats(self, columns: int) -> list[Text]:
        """HP, MP and every stat, wrapped to the width (none is cut off)."""
        view = self.view
        lines = [Text(f"HP {view.hp} · MP {view.mp}", style="bold")]
        for label, value in view.stats:
            part = f"{label} {value}"
            if len(lines[-1].plain) + 3 + len(part) > columns - 1:
                lines.append(Text(part, style=self.style("dim")))
            else:
                lines[-1].append(f" · {part}", style=self.style("dim"))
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
