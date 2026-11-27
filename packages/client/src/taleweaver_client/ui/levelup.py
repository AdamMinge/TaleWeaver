"""The level-up screen: stage raises, ranks and abilities, see what they'd change, then
save them all at once. The server prices nothing here but checks everything."""

from collections.abc import Awaitable, Callable
from typing import ClassVar, Literal

from rich.text import Text
from taleweaver_protocol import LevelRow, LevelUpIntent, LevelUpView
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from .scroll import keep_in_view

HELP = "↑↓ choose · Tab section · + add · - remove · s save · [ ] member · Esc cancel"
LEAVE_FIRST = "Leave without saving? Esc again to leave."
NO_POINTS = "No points left for that."
Section = Literal["attributes", "skills", "abilities"]
SECTIONS: tuple[Section, ...] = ("attributes", "skills", "abilities")
TITLES = {"attributes": "Attributes", "skills": "Skills", "abilities": "Abilities"}
Send = Callable[[LevelUpIntent], Awaitable[None]]


def render_section(title: str, rows: list[LevelRow], cursor: int, focused: bool) -> Text:
    text = Text(title, style="bold")
    if not rows:
        text.append("\n(nothing)", style="dim")
        return text
    width = max(len(r.name) for r in rows)
    for i, r in enumerate(rows):
        row = Text(
            f"\n{r.name.ljust(width)}  {r.value:>2}"
            if r.value or title != "Abilities"
            else f"\n{r.name.ljust(width)}"
        )
        if r.staged:
            row.append(f"  +{r.staged}", style="bold green")
        if r.note:
            row.append(f"  {r.note}", style="dim")
        if i == cursor:
            row.stylize("reverse" if focused else "bold", 1)
        text.append_text(row)
    return text


def render_points(view: LevelUpView) -> Text:
    name = dict(view.members).get(view.member, view.member)
    text = Text(f"{name} · Level {view.level} · XP {view.xp}", style="bold")
    text.append(
        f"\nPoints left: {view.attribute_points} attribute · {view.skill_points} skill"
        f" · {view.ability_picks} ability"
    )
    for label, value in view.preview:
        text.append(f"\n  {label}  {value}")
    if view.problem:
        text.append(f"\n{view.problem}", style="red")
    elif view.done:
        text.append(f"\n{view.done}", style="green")
    return text


class LevelUpScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "move(-1)", "Up", show=False, priority=True),
        Binding("down", "move(1)", "Down", show=False, priority=True),
        Binding("tab", "section", "Section", show=False, priority=True),
        Binding("plus", "stage(1)", "Add", show=False, priority=True),
        Binding("enter", "stage(1)", "Add", show=False, priority=True),
        Binding("minus", "stage(-1)", "Remove", show=False, priority=True),
        Binding("s", "save", "Save", show=False, priority=True),
        Binding("left_square_bracket", "member(-1)", "Member", show=False, priority=True),
        Binding("right_square_bracket", "member(1)", "Member", show=False, priority=True),
        Binding("escape", "leave", "Cancel", show=False, priority=True),
    ]
    DEFAULT_CSS = """
    LevelUpScreen { padding: 0 1; }
    #points { height: auto; }
    #sections { height: 1fr; }
    #attributes-box, #skills-box, #abilities-box { width: 1fr; height: 1fr; border: solid $accent; }
    #notice { height: 1; }
    #help { height: 1; color: $text-muted; }
    """

    def __init__(self, view: LevelUpView, send: Send) -> None:
        super().__init__()
        self._view = view
        self._send = send
        self.section: Section = "attributes"
        self._cursor: dict[Section, int] = {s: 0 for s in SECTIONS}
        self._waiting = False
        self._confirm_leave = False

    def compose(self) -> ComposeResult:
        yield Static("", id="points")
        with Horizontal(id="sections"):
            for section in SECTIONS:
                with VerticalScroll(id=f"{section}-box"):
                    yield Static("", id=section)
        yield Static("", id="notice")
        yield Static(HELP, id="help")

    def on_mount(self) -> None:
        self._draw()

    # --- what the play screen tells it ------------------------------------------------

    def update_view(self, view: LevelUpView) -> None:
        self._view = view
        for section in SECTIONS:
            rows = self._rows(section)
            self._cursor[section] = min(self._cursor[section], max(len(rows) - 1, 0))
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
        self._waiting = False
        self._send_plan("look")

    # --- drawing ----------------------------------------------------------------------

    def _rows(self, section: Section) -> list[LevelRow]:
        return list(getattr(self._view, section))

    def _staged(self) -> bool:
        return bool(self._view.raises or self._view.ranks or self._view.learn)

    def _draw(self) -> None:
        self.query_one("#points", Static).update(render_points(self._view))
        for section in SECTIONS:
            text = render_section(
                TITLES[section], self._rows(section), self._cursor[section], self.section == section
            )
            self.query_one(f"#{section}", Static).update(text)

    def _notice(self, text: str, style: str = "") -> None:
        if self.is_mounted:
            self.query_one("#notice", Static).update(Text(text, style=style))

    # --- keys -------------------------------------------------------------------------

    def _send_plan(
        self,
        action: Literal["look", "save"],
        raises: dict[str, int] | None = None,
        ranks: dict[str, int] | None = None,
        learn: list[str] | None = None,
        member: str | None = None,
    ) -> None:
        if self._waiting:
            return
        view = self._view
        intent = LevelUpIntent(
            member=member or view.member,
            action=action,
            raises=dict(view.raises) if raises is None else raises,
            ranks=dict(view.ranks) if ranks is None else ranks,
            learn=list(view.learn) if learn is None else learn,
        )
        self._confirm_leave = False
        self.set_waiting()
        self.run_worker(self._send(intent), exclusive=False, exit_on_error=False)

    def action_move(self, step: int) -> None:
        rows = self._rows(self.section)
        if rows:
            self._cursor[self.section] = (self._cursor[self.section] + step) % len(rows)
            self._draw()
            keep_in_view(self.query_one(f"#{self.section}-box"), self._cursor[self.section] + 1)

    def action_section(self) -> None:
        self.section = SECTIONS[(SECTIONS.index(self.section) + 1) % len(SECTIONS)]
        self._draw()

    def action_stage(self, step: int) -> None:
        rows = self._rows(self.section)
        i = self._cursor[self.section]
        if self._waiting or not 0 <= i < len(rows):
            return
        row = rows[i]
        if step > 0 and not row.can_add:
            self._notice(row.note or NO_POINTS, "yellow")
            return
        view = self._view
        if self.section == "abilities":
            learn = [a for a in view.learn if a != row.id] + ([row.id] if step > 0 else [])
            self._send_plan("look", learn=learn)
            return
        counts = dict(view.raises if self.section == "attributes" else view.ranks)
        counts[row.id] = max(0, counts.get(row.id, 0) + step)
        counts = {k: n for k, n in counts.items() if n > 0}
        if self.section == "attributes":
            self._send_plan("look", raises=counts)
        else:
            self._send_plan("look", ranks=counts)

    def action_save(self) -> None:
        self._send_plan("save")

    def action_member(self, step: int) -> None:
        ids = [id for id, _ in self._view.members]
        if len(ids) < 2:  # noqa: PLR2004 - someone else to switch to
            return
        here = ids.index(self._view.member) if self._view.member in ids else 0
        self._send_plan("look", {}, {}, [], member=ids[(here + step) % len(ids)])

    def action_leave(self) -> None:
        if self._staged() and not self._confirm_leave:
            self._confirm_leave = True
            self._notice(LEAVE_FIRST, "yellow")
            return
        self.dismiss()
