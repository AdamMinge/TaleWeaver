"""The level-up screen: stage raises, ranks and abilities, see what they'd change, then
save them all at once. The server prices nothing here but checks everything."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import LevelRow, LevelUpIntent, LevelUpView

from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen, windowed

LEAVE_FIRST = "Leave without saving? Esc again to leave."
NO_POINTS = "No points left for that."
Section = Literal["attributes", "skills", "abilities"]
SECTIONS: tuple[Section, ...] = ("attributes", "skills", "abilities")
TITLES = {"attributes": "Attributes", "skills": "Skills", "abilities": "Abilities"}
Send = Callable[[LevelUpIntent], Awaitable[None]]


def render_section(
    title: str, rows: list[LevelRow], cursor: int, focused: bool, theme: Theme
) -> list[Text]:
    """The section's title, then one row each: name, value, what's staged, the note."""
    out = [Text(title, style="bold")]
    if not rows:
        return [*out, Text("(nothing)", style=theme.style("dim"))]
    width = max(len(r.name) for r in rows)
    for i, r in enumerate(rows):
        shown_value = r.value or title != "Abilities"
        row = Text(f"{r.name.ljust(width)}  {r.value:>2}" if shown_value else r.name.ljust(width))
        if r.staged:
            row.append(f"  +{r.staged}", style=theme.style("good"))
        if r.note:
            row.append(f"  {r.note}", style=theme.style("dim"))
        if i == cursor:
            row.stylize("reverse" if focused else "bold")
        out.append(row)
    return out


def render_points(view: LevelUpView, theme: Theme) -> list[Text]:
    name = dict(view.members).get(view.member, view.member)
    out = [
        Text(f"{name} · Level {view.level} · XP {view.xp}", style="bold"),
        Text(
            f"Points left: {view.attribute_points} attribute · {view.skill_points} skill"
            f" · {view.ability_picks} ability"
        ),
    ]
    out += [
        Text(f"  {label}  {value}", style=theme.style("change")) for label, value in view.preview
    ]
    if view.problem:
        out.append(Text(view.problem, style=theme.style("error")))
    elif view.done:
        out.append(Text(view.done, style=theme.style("good")))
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
        return "Level up"

    def hint(self) -> str:
        return "↑↓ choose · Tab section · + add · - remove · s save · [ ] member · Esc cancel"

    def body(self, room: int, columns: int) -> list[Text]:
        points = render_points(self.view, self._theme)
        left = max(0, room - len(points))
        others = [s for s in SECTIONS if s != self.section]
        # the open section gets what's left after the other two's titles and current rows
        out: list[Text] = []
        for section in SECTIONS:
            rows = render_section(
                TITLES[section],
                self._rows(section),
                self.cursor[section],
                self.section == section,
                self._theme,
            )
            title, lines = rows[0], rows[1:]
            if section == self.section:
                height = max(1, left - 1 - 2 * len(others))  # after its own title
                out += [title, *windowed(lines, self.cursor[section], height)]
            else:
                out += [title, *windowed(lines, self.cursor[section], 1)]
        return [*points, *out]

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
