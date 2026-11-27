"""The shop screen: a merchant's wares beside the party's bag, a basket, and the card.

The basket is the player's input: each change sends the whole basket, and the server's
view (priced, clamped to stock and bag) replaces it. The client computes nothing.
"""

from collections.abc import Awaitable, Callable
from typing import ClassVar, Literal

from rich.text import Text
from taleweaver_protocol import ShopIntent, ShopLine, ShopView
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from .scroll import keep_in_view

HELP = "↑↓ choose · ←→ wares/bag · Enter add · - remove · h haggle · m compare · p pay · Esc leave"
LEAVE_FIRST = "Leave without paying? Esc again to leave."
TIMES = chr(0xD7)  # the multiplication sign
Column = Literal["wares", "bag"]
COLUMNS: tuple[Column, ...] = ("wares", "bag")
Send = Callable[[ShopIntent], Awaitable[None]]


def render_column(lines: list[ShopLine], cursor: int, focused: bool) -> Text:
    """One row per line: name, price each, count left, what's in the basket, the note."""
    text = Text()
    if not lines:
        return Text("(nothing)", style="dim")
    width = max(len(line.name) for line in lines)
    for i, line in enumerate(lines):
        if i:
            text.append("\n")
        row = Text(f"{line.name.ljust(width)}  {line.price:>5}  {line.count:>3}")
        if line.basket:
            row.append(f"  {TIMES}{line.basket}", style="bold yellow")
        if line.note:
            row.append(f"  {line.note}", style="dim")
        if i == cursor:
            row.stylize("reverse" if focused else "bold")
        text.append_text(row)
    return text


def render_card(line: ShopLine, view: ShopView) -> Text:
    """What the highlighted item is, and what wearing it would change for the member."""
    text = Text(line.name, style="bold")
    for label, value in line.about:
        text.append(f"\n  {label}  {value}")
    if line.compare:
        member = dict(view.members).get(view.member, view.member)
        text.append(f"\nFor {member}:", style="bold")
        for label, value in line.compare:
            text.append(f"\n  {label}  {value}")
    if line.note:
        text.append(f"\n{line.note}", style="dim")
    return text


def _named(lines: list[ShopLine], counts: dict[str, int]) -> str:
    names = {line.item: line.name for line in lines}
    return ", ".join(
        names.get(i, i) if n == 1 else f"{names.get(i, i)} {TIMES}{n}" for i, n in counts.items()
    )


def render_basket(view: ShopView) -> Text:
    if not view.buys and not view.sells:
        text = Text("Basket empty", style="dim")
    else:
        parts = []
        if view.buys:
            parts.append(f"Buying: {_named(view.wares, view.buys)}")
        if view.sells:
            parts.append(f"Selling: {_named(view.bag, view.sells)}")
        text = Text(" · ".join(parts))
        if view.total > 0:
            money = f"Pay {view.total} {view.currency}"
        elif view.total < 0:
            money = f"Receive {-view.total} {view.currency}"
        else:
            money = "Even"
        text.append(f"\n{money}", style="bold")
    text.append(f" · purse {view.coins} {view.currency}", style="dim")
    if view.problem and (view.buys or view.sells):
        text.append(f"\n{view.problem}", style="red")
    elif view.done:
        text.append(f"\n{view.done}", style="green")
    return text


class ShopScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "move(-1)", "Up", show=False, priority=True),
        Binding("down", "move(1)", "Down", show=False, priority=True),
        Binding("left", "switch", "Wares/bag", show=False, priority=True),
        Binding("right", "switch", "Wares/bag", show=False, priority=True),
        Binding("tab", "switch", "Wares/bag", show=False, priority=True),
        Binding("enter", "add(1)", "Add", show=False, priority=True),
        Binding("plus", "add(1)", "Add", show=False, priority=True),
        Binding("minus", "add(-1)", "Remove", show=False, priority=True),
        Binding("h", "haggle", "Haggle", show=False, priority=True),
        Binding("m", "member", "Compare", show=False, priority=True),
        Binding("p", "pay", "Pay", show=False, priority=True),
        Binding("escape", "leave", "Leave", show=False, priority=True),
    ]
    DEFAULT_CSS = """
    ShopScreen { padding: 0 1; }
    #header { height: auto; }
    #columns { height: 1fr; }
    #wares-box, #bag-box { width: 1fr; height: 1fr; border: solid $accent; }
    #card-box { height: 8; }
    #basket { height: auto; }
    #notice { height: 1; }
    #help { height: 1; color: $text-muted; }
    """

    def __init__(self, view: ShopView, send: Send) -> None:
        super().__init__()
        self._view = view
        self._send = send
        self.column: Column = "wares"
        self._cursor: dict[Column, int] = {"wares": 0, "bag": 0}
        self._waiting = False
        self._confirm_leave = False

    def compose(self) -> ComposeResult:
        yield Static("", id="header")
        with Horizontal(id="columns"):
            with VerticalScroll(id="wares-box"):
                yield Static("", id="wares")
            with VerticalScroll(id="bag-box"):
                yield Static("", id="bag")
        with VerticalScroll(id="card-box"):
            yield Static("", id="card")
        yield Static("", id="basket")
        yield Static("", id="notice")
        yield Static(HELP, id="help")

    def on_mount(self) -> None:
        self._draw()

    # --- what the play screen tells it ------------------------------------------------

    def update_view(self, view: ShopView) -> None:
        """The server's answer: its basket replaces ours; the cursor stays on its item."""
        held = {c: self._item_at(c) for c in COLUMNS}
        self._view = view
        for column in COLUMNS:
            ids = [line.item for line in self._lines(column)]
            if held[column] in ids:
                self._cursor[column] = ids.index(held[column])  # type: ignore[arg-type]
            else:
                self._cursor[column] = min(self._cursor[column], max(len(ids) - 1, 0))
        self._waiting = False
        self._notice("")
        if self.is_mounted:
            self._draw()

    @property
    def waiting(self) -> bool:
        """A request is with the server (closing now leaves its answer unasked-for)."""
        return self._waiting

    def resync(self) -> None:
        """After a reconnect: ask again with the basket the server last confirmed (an answer
        lost on the old connection would otherwise leave the screen waiting)."""
        self._waiting = False
        self._intent("look")

    def show_error(self, text: str) -> None:
        self._waiting = False
        self._notice(text, "red")

    def set_waiting(self, text: str = "…") -> None:
        self._waiting = True
        self._notice(text, "dim")

    # --- drawing ----------------------------------------------------------------------

    def _lines(self, column: Column) -> list[ShopLine]:
        return self._view.wares if column == "wares" else self._view.bag

    def _item_at(self, column: Column) -> str | None:
        lines = self._lines(column)
        i = self._cursor[column]
        return lines[i].item if 0 <= i < len(lines) else None

    def _draw(self) -> None:
        view = self._view
        header = Text(f"{view.merchant_name} · {view.attitude}", style="bold")
        if view.haggle:
            header.append(f" · {view.haggle}")
        elif view.can_haggle:
            header.append(" · h: haggle", style="dim")
        self.query_one("#header", Static).update(header)
        for column in COLUMNS:
            title = Text("Wares" if column == "wares" else "Your bag", style="bold")
            title.append("\n")
            title.append_text(
                render_column(self._lines(column), self._cursor[column], self.column == column)
            )
            self.query_one(f"#{column}", Static).update(title)
        lines = self._lines(self.column)
        i = self._cursor[self.column]
        card = render_card(lines[i], view) if 0 <= i < len(lines) else Text("")
        self.query_one("#card", Static).update(card)
        self.query_one("#basket", Static).update(render_basket(view))

    def _notice(self, text: str, style: str = "") -> None:
        if self.is_mounted:
            self.query_one("#notice", Static).update(Text(text, style=style))

    # --- keys -------------------------------------------------------------------------

    def _intent(self, action: Literal["look", "haggle", "pay"], **change: object) -> None:
        if self._waiting:
            return
        view = self._view
        fields: dict[str, object] = {
            "merchant": view.merchant,
            "action": action,
            "buys": dict(view.buys),
            "sells": dict(view.sells),
            "member": view.member,
        }
        fields.update(change)
        self._confirm_leave = False
        self.set_waiting()
        self.run_worker(
            self._send(ShopIntent.model_validate(fields)), exclusive=False, exit_on_error=False
        )

    def action_move(self, step: int) -> None:
        lines = self._lines(self.column)
        if lines:
            self._cursor[self.column] = (self._cursor[self.column] + step) % len(lines)
            self._draw()
            keep_in_view(self.query_one(f"#{self.column}-box"), self._cursor[self.column] + 1)

    def action_switch(self) -> None:
        self.column = "bag" if self.column == "wares" else "wares"
        self._draw()

    def action_add(self, step: int) -> None:
        item = self._item_at(self.column)
        if item is None:
            return
        key = "buys" if self.column == "wares" else "sells"
        basket = dict(getattr(self._view, key))
        basket[item] = max(0, basket.get(item, 0) + step)
        basket = {i: n for i, n in basket.items() if n > 0}
        self._intent("look", **{key: basket})

    def action_haggle(self) -> None:
        self._intent("haggle")

    def action_pay(self) -> None:
        self._intent("pay")

    def action_member(self) -> None:
        ids = [id for id, _ in self._view.members]
        if len(ids) < 2:  # noqa: PLR2004 - someone else to compare with
            return
        here = ids.index(self._view.member) if self._view.member in ids else 0
        self._intent("look", member=ids[(here + 1) % len(ids)])

    def action_leave(self) -> None:
        if (self._view.buys or self._view.sells) and not self._confirm_leave:
            self._confirm_leave = True
            self._notice(LEAVE_FIRST, "yellow")
            return
        self.dismiss()
