"""The level-up screen: stage raises, ranks and abilities, see what they'd change, then
save them all at once. The server prices nothing here but checks everything."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import LevelRow, LevelUpIntent, LevelUpView

from ..frame import CHOSEN, Block, Row, bar, fit, keys, ratio
from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen
from .card import ARROW

LEAVE_FIRST = "Leave without saving? Esc again to leave."
NO_POINTS = "No points left for that."
Section = Literal["attributes", "skills", "abilities"]
SECTIONS: tuple[Section, ...] = ("attributes", "skills", "abilities")
Send = Callable[[LevelUpIntent], Awaitable[None]]


def render_section(
    rows: list[LevelRow], cursor: int, focused: bool, theme: Theme, *, numbered: bool = True
) -> list[Text]:
    """One row each: the chosen mark (when this section has focus), the name, the value
    (abilities have none), what's staged in green, the note."""
    if not rows:
        return [Text("  (nothing)", style=theme.style("dim"))]
    width = max(len(r.name) for r in rows)
    out = []
    for i, r in enumerate(rows):
        here = i == cursor and focused
        row = Text(CHOSEN + " " if here else "  ", style=theme.style("chosen"))
        row.append(r.name.ljust(width), style=theme.style("heading") if here else "")
        if numbered:  # attributes and skills, untrained ones at 0; abilities have no value
            row.append(f"  {r.value:>2}", style=theme.style("heading"))
        if r.staged:
            row.append(f"  +{r.staged}", style=theme.style("good"))
        if r.note:
            row.append(f"  {r.note}", style=theme.style("dim"))
        out.append(row)
    return out


def render_points(view: LevelUpView, theme: Theme) -> list[Text]:
    """The XP bar, the points left (each kind its colour) and what the plan changes."""
    xp = Text("XP ", style=theme.style("dim"))
    pair = ratio(view.xp)
    if pair:
        xp.append_text(bar(*pair, 24, theme.style("status_effect"), theme.style("rule"))).append(
            " "
        )
    xp.append(view.xp, style=theme.style("status_effect"))
    points = Text("Points left  ", style=theme.style("dim"))
    for count, what, style in (
        (view.attribute_points, "attribute", "frame_attrs"),
        (view.skill_points, "skill", "frame_skills"),
        (view.ability_picks, "ability", "frame_level"),
    ):
        points.append(f"● {count} {what}   ", style=theme.style(style))
    out = [xp, points]
    for label, value in view.preview:
        before, arrow, after = value.partition(ARROW)
        row = Text(f"  {label}  ", style=theme.style("dim")).append(before)
        out.append(
            row.append(arrow, style=theme.style("rule")).append(after, style=theme.style("change"))
        )
    return out


class LevelUpScreen(InlineScreen):
    kind: ClassVar[str] = "levelup"

    def __init__(self, io: TermIO, theme: Theme, view: LevelUpView, send: Send) -> None:
        super().__init__(io, theme)
        self.view: LevelUpView = view
        self._send = send
        self.section: Section = "attributes"
        self.cursor: dict[Section, int] = dict.fromkeys(SECTIONS, 0)
        self._confirm_leave = False
        self._tasks: set[asyncio.Future[Any]] = set()

    def update_view(self, view: LevelUpView) -> None:
        super().update_view(view)
        for section in SECTIONS:
            rows = self._rows(section)
            self.cursor[section] = min(self.cursor[section], max(len(rows) - 1, 0))

    def resync(self) -> None:
        self.waiting = False
        self._send_plan("look")

    def _rows(self, section: Section) -> list[LevelRow]:
        return list(getattr(self.view, section))

    def _staged(self) -> bool:
        return bool(self.view.raises or self.view.ranks or self.view.learn)

    def title(self) -> str:
        return "LEVEL UP"

    def hint(self) -> Text:
        pairs = [("↑↓", "choose"), ("⇥", "section"), ("+ -", "plan"), ("s", "save")]
        return keys([*pairs, ("[ ]", "member"), ("Esc", "cancel")], self._theme)

    def _section(self, section: Section, name: str, style: str) -> Block:
        lines = render_section(
            self._rows(section),
            self.cursor[section],
            self.section == section,
            self._theme,
            numbered=section != "abilities",
        )
        cursor = self.cursor[section] if self._rows(section) else None
        return Block(
            name,
            self.style(style),
            lines,
            cursor=cursor,
            minimum=2 if section == self.section else 1,
        )

    def _header(self, title: Text, lines: list[Text]) -> Block:
        return Block(title, self.style("frame_level"), lines, minimum=len(lines))  # all of it

    def body(self, room: int, columns: int) -> list[Text]:
        view = self.view
        name = dict(view.members).get(view.member, view.member)
        title = Text("LEVEL UP  ", style=self.style("frame_level"))
        title.append(f"{name} · Level {view.level}", style=self.style("heading"))
        rows: list[Row] = [
            self._header(title, render_points(view, self._theme)),
            (
                self._section("attributes", "ATTRIBUTES", "frame_attrs"),
                self._section("skills", "SKILLS", "frame_skills"),
            ),
            self._section("abilities", "ABILITIES", "frame_level"),
        ]
        if view.problem:
            rows.append(Text(view.problem, style=self.style("error")))
        elif view.done:
            rows.append(Text(view.done, style=self.style("good")))
        return fit(rows, room, columns, self._theme)

    def _send_plan(
        self,
        action: Literal["look", "save"],
        raises: dict[str, int] | None = None,
        ranks: dict[str, int] | None = None,
        learn: list[str] | None = None,
        member: str | None = None,
    ) -> None:
        if self.waiting:
            return
        view = self.view
        intent = LevelUpIntent(
            member=member or view.member,
            action=action,
            raises=dict(view.raises) if raises is None else raises,
            ranks=dict(view.ranks) if ranks is None else ranks,
            learn=list(view.learn) if learn is None else learn,
        )
        self._confirm_leave = False
        self.set_waiting("…")
        task = asyncio.ensure_future(self._send(intent))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _stage(self, step: int) -> None:
        rows = self._rows(self.section)
        i = self.cursor[self.section]
        if self.waiting or not 0 <= i < len(rows):
            return
        row = rows[i]
        if step > 0 and not row.can_add:
            self.notice = row.note or NO_POINTS
            return
        view = self.view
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

    def bind(self, kb: KeyBindings) -> None:
        def move(step: int) -> None:
            rows = self._rows(self.section)
            if rows:
                self.cursor[self.section] = (self.cursor[self.section] + step) % len(rows)

        @kb.add("up")
        def _up(event: KeyPressEvent) -> None:
            move(-1)

        @kb.add("down")
        def _down(event: KeyPressEvent) -> None:
            move(1)

        @kb.add("tab")
        def _section(event: KeyPressEvent) -> None:
            self.section = SECTIONS[(SECTIONS.index(self.section) + 1) % len(SECTIONS)]

        @kb.add("+")
        @kb.add("enter")
        def _add(event: KeyPressEvent) -> None:
            self._stage(1)

        @kb.add("-")
        def _remove(event: KeyPressEvent) -> None:
            self._stage(-1)

        @kb.add("s")
        def _save(event: KeyPressEvent) -> None:
            self._send_plan("save")

        def member(step: int) -> None:
            ids = [id for id, _ in self.view.members]
            if len(ids) < 2:  # noqa: PLR2004 - someone else to level
                return
            here = ids.index(self.view.member) if self.view.member in ids else 0
            self._send_plan("look", {}, {}, [], member=ids[(here + step) % len(ids)])

        @kb.add("[")
        def _previous(event: KeyPressEvent) -> None:
            member(-1)

        @kb.add("]")
        def _next(event: KeyPressEvent) -> None:
            member(1)

        @kb.add("escape")
        def _leave(event: KeyPressEvent) -> None:
            if self._staged() and not self._confirm_leave:
                self._confirm_leave = True
                self.notice = LEAVE_FIRST
                return
            self.close(None)
