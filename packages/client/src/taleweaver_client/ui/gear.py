"""The gear screen: one member's worn slots beside the party's bag. Enter acts at once
(wear, drink or take off); the server answers with the new view and a story line."""

from collections.abc import Awaitable, Callable
from typing import ClassVar, Literal

from rich.text import Text
from taleweaver_protocol import GearIntent, GearLine, GearView, WornLine
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from .scroll import keep_in_view

HELP = "↑↓ choose · ←→ worn/bag · Enter wear/drink/take off · [ ] member · Esc close"
TIMES = chr(0xD7)  # the multiplication sign
Column = Literal["worn", "bag"]
COLUMNS: tuple[Column, ...] = ("worn", "bag")
Send = Callable[[GearIntent], Awaitable[None]]


def _cursor_row(row: Text, i: int, cursor: int, focused: bool) -> Text:
    if i == cursor:
        row.stylize("reverse" if focused else "bold")
    return row


def render_worn(lines: list[WornLine], cursor: int, focused: bool) -> Text:
    width = max((len(line.label) for line in lines), default=0)
    text = Text()
    for i, line in enumerate(lines):
        if i:
            text.append("\n")
        row = Text(f"{line.label.ljust(width)}  ")
        row.append(line.name, style="" if line.item else "dim")
        text.append_text(_cursor_row(row, i, cursor, focused))
    return text


def render_bag(lines: list[GearLine], cursor: int, focused: bool) -> Text:
    if not lines:
        return Text("(nothing)", style="dim")
    width = max(len(line.name) for line in lines)
    text = Text()
    for i, line in enumerate(lines):
        if i:
            text.append("\n")
        row = Text(line.name.ljust(width))
        if line.count > 1:
            row.append(f" {TIMES}{line.count}")
        if line.action:
            row.append(f"  {line.action}", style="cyan")
        if line.note:
            row.append(f"  {line.note}", style="dim")
        text.append_text(_cursor_row(row, i, cursor, focused))
    return text


def render_card(line: WornLine | GearLine, column: Column) -> Text:
    if isinstance(line, WornLine) and not line.item:
        return Text(f"{line.label}: nothing worn", style="dim")
    text = Text(line.name, style="bold")
    for label, value in line.about:
        text.append(f"\n  {label}  {value}")
    if line.compare:
        text.append("\nIf taken off:" if column == "worn" else "\nIf worn:", style="bold")
        for label, value in line.compare:
            text.append(f"\n  {label}  {value}")
    return text


def render_stats(view: GearView) -> Text:
    name = dict(view.members).get(view.member, view.member)
    text = Text(f"{name} · HP {view.hp} · MP {view.mp}", style="bold")
    for label, value in view.stats:
        text.append(f"\n{label}  {value}")
    return text


class GearScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "move(-1)", "Up", show=False, priority=True),
        Binding("down", "move(1)", "Down", show=False, priority=True),
        Binding("left", "switch", "Worn/bag", show=False, priority=True),
        Binding("right", "switch", "Worn/bag", show=False, priority=True),
        Binding("tab", "switch", "Worn/bag", show=False, priority=True),
        Binding("enter", "act", "Act", show=False, priority=True),
        Binding("left_square_bracket", "member(-1)", "Member", show=False, priority=True),
        Binding("right_square_bracket", "member(1)", "Member", show=False, priority=True),
        Binding("escape", "close", "Close", show=False, priority=True),
    ]
    DEFAULT_CSS = """
    GearScreen { padding: 0 1; }
    #columns { height: 1fr; }
    #worn-box, #bag-box, #stats-box { width: 1fr; height: 1fr; border: solid $accent; }
    #card-box { height: 8; }
    #done { height: auto; color: $success; }
    #notice { height: 1; }
    #help { height: 1; color: $text-muted; }
    """

    def __init__(self, view: GearView, send: Send) -> None:
        super().__init__()
        self._view = view
        self._send = send
        self.column: Column = "worn"
        self._cursor: dict[Column, int] = {"worn": 0, "bag": 0}
        self._waiting = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="columns"):
            with VerticalScroll(id="worn-box"):
                yield Static("", id="worn")
            with VerticalScroll(id="bag-box"):
                yield Static("", id="bag")
            with VerticalScroll(id="stats-box"):
                yield Static("", id="stats")
        with VerticalScroll(id="card-box"):
            yield Static("", id="card")
        yield Static("", id="done")
        yield Static("", id="notice")
        yield Static(HELP, id="help")

    def on_mount(self) -> None:
        self._draw()

    # --- what the play screen tells it ------------------------------------------------

    def update_view(self, view: GearView) -> None:
        held = {c: self._item_at(c) for c in COLUMNS}
        self._view = view
        for column in COLUMNS:
            ids = [self._key(line) for line in self._lines(column)]
            if held[column] in ids:
                self._cursor[column] = ids.index(held[column])  # type: ignore[arg-type]
            else:
                self._cursor[column] = min(self._cursor[column], max(len(ids) - 1, 0))
        self._waiting = False
        self._notice("")
        if self.is_mounted:
            self._draw()

    def show_error(self, text: str) -> None:
        self._waiting = False
        self._notice(text, "red")

    def set_waiting(self, text: str = "…") -> None:
        self._waiting = True
        self._notice(text, "dim")

    @property
    def waiting(self) -> bool:
        """A request is with the server (closing now leaves its answer unasked-for)."""
        return self._waiting

    def resync(self) -> None:
        """After a reconnect: ask again (an answer lost with the old connection)."""
        self._waiting = False
        self._intent("look")

    # --- drawing ----------------------------------------------------------------------

    def _lines(self, column: Column) -> list[WornLine] | list[GearLine]:
        return self._view.worn if column == "worn" else self._view.bag

    @staticmethod
    def _key(line: WornLine | GearLine) -> str:
        return line.slot if isinstance(line, WornLine) else line.item

    def _item_at(self, column: Column) -> str | None:
        lines = self._lines(column)
        i = self._cursor[column]
        return self._key(lines[i]) if 0 <= i < len(lines) else None

    def _current(self) -> WornLine | GearLine | None:
        lines = self._lines(self.column)
        i = self._cursor[self.column]
        return lines[i] if 0 <= i < len(lines) else None

    def _draw(self) -> None:
        view = self._view
        worn = Text("Worn", style="bold")
        worn.append("\n")
        worn.append_text(render_worn(view.worn, self._cursor["worn"], self.column == "worn"))
        self.query_one("#worn", Static).update(worn)
        bag = Text("Bag", style="bold")
        bag.append("\n")
        bag.append_text(render_bag(view.bag, self._cursor["bag"], self.column == "bag"))
        self.query_one("#bag", Static).update(bag)
        self.query_one("#stats", Static).update(render_stats(view))
        line = self._current()
        self.query_one("#card", Static).update(render_card(line, self.column) if line else "")
        self.query_one("#done", Static).update(Text(view.done))

    def _notice(self, text: str, style: str = "") -> None:
        if self.is_mounted:
            self.query_one("#notice", Static).update(Text(text, style=style))

    # --- keys -------------------------------------------------------------------------

    def _intent(self, action: Literal["look", "wear", "take_off", "use"], **fields: str) -> None:
        if self._waiting:
            return
        member = fields.pop("member", self._view.member)
        self.set_waiting()
        intent = GearIntent(member=member, action=action, **fields)
        self.run_worker(self._send(intent), exclusive=False, exit_on_error=False)

    def action_move(self, step: int) -> None:
        lines = self._lines(self.column)
        if lines:
            self._cursor[self.column] = (self._cursor[self.column] + step) % len(lines)
            self._draw()
            keep_in_view(self.query_one(f"#{self.column}-box"), self._cursor[self.column] + 1)

    def action_switch(self) -> None:
        self.column = "bag" if self.column == "worn" else "worn"
        self._draw()

    def action_act(self) -> None:
        line = self._current()
        if isinstance(line, WornLine):
            if line.item:
                self._intent("take_off", slot=line.slot)
        elif isinstance(line, GearLine):
            if line.action == "wear":
                self._intent("wear", item=line.item)
            elif line.action == "drink":
                self._intent("use", item=line.item)
            elif line.note and not self._waiting:
                self._notice(line.note, "yellow")

    def action_member(self, step: int) -> None:
        ids = [id for id, _ in self._view.members]
        if len(ids) < 2:  # noqa: PLR2004 - someone else to switch to
            return
        here = ids.index(self._view.member) if self._view.member in ids else 0
        self._intent("look", member=ids[(here + step) % len(ids)])

    def action_close(self) -> None:
        self.dismiss()
