"""The shop screen: a merchant's wares beside the party's bag, a basket, and the card.
The basket is the player's input: each change sends the whole basket, and the server's
view (priced, clamped to stock and bag) replaces it. The client computes nothing."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import ShopIntent, ShopLine, ShopView

from ..io import TermIO
from ..theme import Theme
from .base import WIDE, InlineScreen, beside, windowed
from .card import item_card

LEAVE_FIRST = "Leave without paying? Esc again to leave."
HINT = "↑↓ choose · ←→ wares/bag · Enter add · - remove · h haggle · m compare · p pay · Esc leave"
TIMES = chr(0xD7)  # the multiplication sign
Column = Literal["wares", "bag"]
COLUMNS: tuple[Column, ...] = ("wares", "bag")
Send = Callable[[ShopIntent], Awaitable[None]]


def render_column(lines: list[ShopLine], cursor: int, focused: bool, theme: Theme) -> list[Text]:
    """One row per line: name, price each, count left, what's in the basket, the note."""
    if not lines:
        return [Text("(nothing)", style=theme.style("dim"))]
    width = max(len(line.name) for line in lines)
    rows = []
    for i, line in enumerate(lines):
        row = Text(f"{line.name.ljust(width)}  {line.price:>5}  {line.count:>3}")
        if line.basket:
            row.append(f"  {TIMES}{line.basket}", style=theme.style("gold"))
        if line.note:
            row.append(f"  {line.note}", style=theme.style("dim"))
        if i == cursor:
            row.stylize("reverse" if focused else "bold")
        rows.append(row)
    return rows


def render_card(line: ShopLine, view: ShopView, theme: Theme) -> list[Text]:
    """What the highlighted item is, and what wearing it would change for the member."""
    member = dict(view.members).get(view.member, view.member)
    rows = item_card(line.name, line.about, line.compare, f"For {member}:", theme)
    if line.note:
        rows.append(Text(line.note, style=theme.style("dim")))
    return rows


def _named(lines: list[ShopLine], counts: dict[str, int]) -> str:
    names = {line.item: line.name for line in lines}
    return ", ".join(
        names.get(i, i) if n == 1 else f"{names.get(i, i)} {TIMES}{n}" for i, n in counts.items()
    )


def render_basket(view: ShopView, theme: Theme) -> list[Text]:
    purse = f" · purse {view.coins} {view.currency}"
    if not view.buys and not view.sells:
        rows = [Text("Basket empty", style=theme.style("dim")).append(purse)]
    else:
        parts = []
        if view.buys:
            parts.append(f"Buying: {_named(view.wares, view.buys)}")
        if view.sells:
            parts.append(f"Selling: {_named(view.bag, view.sells)}")
        if view.total > 0:
            money = f"Pay {view.total} {view.currency}"
        elif view.total < 0:
            money = f"Receive {-view.total} {view.currency}"
        else:
            money = "Even"
        rows = [
            Text(" · ".join(parts)),
            Text(money, style="bold").append(purse, style=theme.style("dim")),
        ]
    if view.problem and (view.buys or view.sells):
        rows.append(Text(view.problem, style=theme.style("error")))
    elif view.done:
        rows.append(Text(view.done, style=theme.style("good")))
    return rows


class ShopScreen(InlineScreen):
    kind: ClassVar[str] = "shop"

    def __init__(self, io: TermIO, theme: Theme, view: ShopView, send: Send) -> None:
        super().__init__(io, theme)
        self.view: ShopView = view
        self._send = send
        self.column: Column = "wares"
        self.cursor: dict[Column, int] = {"wares": 0, "bag": 0}
        self._confirm_leave = False
        self._tasks: set[asyncio.Future[Any]] = set()

    # --- what play tells it ---------------------------------------------------------------

    def update_view(self, view: ShopView) -> None:
        """The server's answer: its basket replaces ours; the cursor stays on its item."""
        held = {c: self._item_at(c) for c in COLUMNS}
        super().update_view(view)
        for column in COLUMNS:
            ids = [line.item for line in self._lines(column)]
            item = held[column]
            if item in ids:
                self.cursor[column] = ids.index(item)
            else:
                self.cursor[column] = min(self.cursor[column], max(len(ids) - 1, 0))

    def resync(self) -> None:
        """After a reconnect: ask again with the basket the server last confirmed."""
        self.waiting = False
        self._intent("look")

    # --- drawing -------------------------------------------------------------------------------

    def _lines(self, column: Column) -> list[ShopLine]:
        return self.view.wares if column == "wares" else self.view.bag

    def _item_at(self, column: Column) -> str | None:
        lines, i = self._lines(column), self.cursor[column]
        return lines[i].item if 0 <= i < len(lines) else None

    def title(self) -> str:
        return f"Shop · {self.view.merchant_name}"

    def hint(self) -> str:
        return HINT

    def body(self, room: int, columns: int) -> list[Text]:
        view = self.view
        header = Text(view.attitude, style=self.style("dim"))
        if view.haggle:
            header.append(f" · {view.haggle}")
        elif view.can_haggle:
            header.append(" · h: haggle", style=self.style("dim"))
        basket = render_basket(view, self._theme)
        lines, i = self._lines(self.column), self.cursor[self.column]
        card = render_card(lines[i], view, self._theme) if 0 <= i < len(lines) else []
        left = max(0, room - 1 - len(basket))
        list_rows = max(
            2, min(left - min(len(card), left // 3), max(len(view.wares), len(view.bag)) + 1)
        )
        blocks = []
        for column in COLUMNS:
            title = Text("Wares" if column == "wares" else "Your bag", style="bold")
            rows = render_column(
                self._lines(column), self.cursor[column], self.column == column, self._theme
            )
            blocks.append((title, rows, self.cursor[column]))
        if columns >= WIDE:
            (wt, wr, wc), (bt, br, bc) = blocks
            listing = beside(
                [wt, *windowed(wr, wc, list_rows - 1)],
                [bt, *windowed(br, bc, list_rows - 1)],
                columns,
            )
        else:
            each = max(1, (list_rows - 2) // 2)
            listing = [
                t for title, rows, cur in blocks for t in (title, *windowed(rows, cur, each))
            ]
        card = card[: max(0, left - len(listing))]
        return [header, *listing, *card, *basket]

    # --- keys ------------------------------------------------------------------------------------

    def _intent(self, action: Literal["look", "haggle", "pay"], **change: object) -> None:
        if self.waiting:
            return
        view = self.view
        fields: dict[str, object] = {
            "merchant": view.merchant,
            "action": action,
            "buys": dict(view.buys),
            "sells": dict(view.sells),
            "member": view.member,
        }
        fields.update(change)
        self._confirm_leave = False
        self.set_waiting("…")
        task = asyncio.ensure_future(self._send(ShopIntent.model_validate(fields)))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def bind(self, kb: KeyBindings) -> None:
        def move(step: int) -> None:
            lines = self._lines(self.column)
            if lines:
                self.cursor[self.column] = (self.cursor[self.column] + step) % len(lines)

        def add(step: int) -> None:
            item = self._item_at(self.column)
            if item is None:
                return
            key = "buys" if self.column == "wares" else "sells"
            basket = dict(getattr(self.view, key))
            basket[item] = max(0, basket.get(item, 0) + step)
            self._intent("look", **{key: {i: n for i, n in basket.items() if n > 0}})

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
            self.column = "bag" if self.column == "wares" else "wares"

        @kb.add("enter")
        @kb.add("+")
        def _add(event: KeyPressEvent) -> None:
            add(1)

        @kb.add("-")
        def _remove(event: KeyPressEvent) -> None:
            add(-1)

        @kb.add("h")
        def _haggle(event: KeyPressEvent) -> None:
            self._intent("haggle")

        @kb.add("p")
        def _pay(event: KeyPressEvent) -> None:
            self._intent("pay")

        @kb.add("m")
        def _member(event: KeyPressEvent) -> None:
            ids = [id for id, _ in self.view.members]
            if len(ids) < 2:  # noqa: PLR2004 - someone else to compare with
                return
            here = ids.index(self.view.member) if self.view.member in ids else 0
            self._intent("look", member=ids[(here + 1) % len(ids)])

        @kb.add("escape")
        def _leave(event: KeyPressEvent) -> None:
            if (self.view.buys or self.view.sells) and not self._confirm_leave:
                self._confirm_leave = True
                self.notice = LEAVE_FIRST
                return
            self.close(None)
