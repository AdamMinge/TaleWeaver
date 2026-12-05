"""The fight screen: the server's `FightView` drawn as it comes, and the player's pick.
The client works nothing out: choices are the server's labels; a pick sends the choice's
index and the view's step, and waits for the next view (or an error)."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import FightChoice, FightView

from ..frame import CHOSEN, Block, Row, bar, fit, keys
from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen

GROUPS = ("actions", "abilities", "items")
GROUP_LABELS = {"actions": "Actions", "abilities": "Abilities", "items": "Items"}
OUTCOMES = {"victory": "Victory", "defeat": "Defeat", "fled": "Fled"}
OUTCOME_LINES = {
    "victory": "The fight is won.",
    "defeat": "The party has fallen.",
    "fled": "You got away.",
}
OUTCOME_STYLES = {"victory": "frame_loot", "defeat": "frame_foes", "fled": "frame_move"}
CONTINUE = "Enter: continue"
NOT_YET = "Finish the fight first."
BAR = 10
LOG_ROWS = 4
NAME = 12  # a combatant's name column
LABEL = 26  # a choice's label column
MIN_CHOICES = 3
SIDE_STYLE = {"party": "hp_ok", "enemy": "error"}
NEXT = chr(0x203A)  # the turn order's small angle

Pick = Callable[[int, int], Awaitable[None]]  # (choice index, view step)


def render_turn_order(view: FightView, theme: Theme) -> Text:
    """The turn order: the one acting now in the chosen colour, the rest by side."""
    sides = {c.id: c.side for c in view.combatants}
    text = Text()
    for i, name in enumerate(view.next_up):
        if i:
            text.append(f" {NEXT} ", style=theme.style("rule"))
        if i == 0 and view.actor and name == view.actor:
            text.append(f"▶ {name}", style=theme.style("chosen"))
            continue
        side = sides.get(view.turn_order[i], "") if i < len(view.turn_order) else ""
        text.append(name, style=theme.style(SIDE_STYLE.get(side, "")))
    return text


def render_side(view: FightView, side: str, theme: Theme) -> tuple[list[Text], frozenset[int]]:
    """Each combatant on `side`: a line with `▶`/`★`, the name and the HP bar; then, given
    up first when rows run short, a line with the MP bar, statuses and what's known."""
    lines: list[Text] = []
    optional: set[int] = set()
    for c in (c for c in view.combatants if c.side == side):
        if not c.alive:
            lines.append(Text(f"✝ {c.name}  down", style=theme.style("dim")))
            continue
        mark = "▶ " if side == "party" and c.name == view.actor else "★ " if c.boss else "  "
        line = Text(mark, style=theme.style("chosen"))
        line.append(c.name.ljust(NAME)[:NAME] + " ", style=theme.style("heading"))
        hp = theme.hp_style(c.hp, c.max_hp)
        line.append("♥ ", style=hp).append_text(bar(c.hp, c.max_hp, BAR, hp, theme.style("rule")))
        line.append(f" {c.hp}/{c.max_hp}", style=hp)
        lines.append(line)
        detail = Text("  ")
        if c.max_mp > 0:
            mp = theme.style("mp")
            detail.append("◆ ", style=mp).append_text(
                bar(c.mp, c.max_mp, 5, mp, theme.style("rule"))
            )
            detail.append(f" {c.mp}/{c.max_mp} ", style=mp)
        if c.statuses:
            detail.append(" " + ", ".join(c.statuses), style=theme.style("status_effect"))
        for known in c.known:
            detail.append(f"  {known}", style=theme.style("weakness"))
        if detail.plain.strip():
            optional.add(len(lines))
            lines.append(detail)
    return lines, frozenset(optional)


def group_choices(view: FightView) -> dict[str, list[FightChoice]]:
    return {g: [c for c in view.choices if c.group == g] for g in GROUPS}


def _lines(text: Text) -> list[Text]:
    return list(text.split("\n")) if text.plain else []


class FightScreen(InlineScreen):
    kind: ClassVar[str] = "fight"
    framed: ClassVar[bool] = True

    def __init__(self, io: TermIO, theme: Theme, view: FightView, pick: Pick) -> None:
        super().__init__(io, theme)
        self.view: FightView = view
        self._pick = pick
        self.tab = "actions"
        self.cursor = 0
        self.log: list[str] = []
        self._log_step, self._log_count = -1, 0
        self._ended = ""  # the fight ended unseen (while away): this instead of an outcome
        self._picking: asyncio.Task[None] | None = None
        self._take_log(view)

    # --- what play tells it ------------------------------------------------------------

    def update_view(self, view: FightView) -> None:
        self._ended = ""  # the fight goes on after all (a reconnect's late status line)
        self._take_log(view)
        super().update_view(view)
        if not self._shown():
            self.tab = "actions"
        self.cursor = min(self.cursor, max(len(self._shown()) - 1, 0))

    def end(self, text: str) -> None:
        """The fight ended while the player was away, or for good: say so; Enter closes."""
        self._ended, self.waiting, self.notice = text, False, ""
        self.invalidate()

    def _take_log(self, view: FightView) -> None:
        """The view's lines not taken yet: a view of the same step (a reconnect) repeats
        what was shown; a new step's lines are all new."""
        if view.step != self._log_step:
            self._log_step, self._log_count = view.step, 0
        self.log += view.log[self._log_count :]
        self._log_count = max(self._log_count, len(view.log))

    # --- drawing ---------------------------------------------------------------------------

    @property
    def over(self) -> bool:
        return bool(self.view.outcome or self._ended)

    def _shown(self) -> list[FightChoice]:
        return group_choices(self.view)[self.tab]

    def title(self) -> str:
        return "FIGHT"

    def hint(self) -> Text:
        if self.over:
            return keys([("⏎", "continue")], self._theme)
        moves = [("↑↓", "choose"), ("⏎", "act"), ("⇥ ←→", "actions/abilities/items")]
        return keys([*moves, ("1-9", "pick")], self._theme)

    def _move_title(self) -> Text:
        title = Text(f"{self.view.actor}'s move  ", style=self.style("frame_move"))
        for group in GROUPS:
            label = GROUP_LABELS[group]
            chosen = group == self.tab
            title.append(
                f"[{label}]" if chosen else f" {label} ",
                style=self.style("chosen" if chosen else "dim"),
            )
            title.append(" ")
        return title

    def _move(self) -> Block:
        if self.over:
            name = (
                "FIGHT OVER" if self._ended else OUTCOMES.get(self.view.outcome, self.view.outcome)
            )
            said = self._ended or OUTCOME_LINES.get(self.view.outcome, "")
            lines = [Text(said), Text(CONTINUE, style=self.style("key"))]
            return Block(
                name.upper(), self.style(OUTCOME_STYLES.get(self.view.outcome, "frame_move")), lines
            )
        shown = self._shown()
        rows = []
        for i, choice in enumerate(shown):
            mark = CHOSEN + " " if i == self.cursor else "  "
            row = Text(mark, style=self.style("chosen"))
            row.append(f"{i + 1}  ", style=self.style("dim"))
            row.append(
                choice.label.ljust(LABEL),
                style="bold" if i == self.cursor and self._theme.color else "",
            )
            if choice.detail:
                row.append(f"  {choice.detail}", style=self.style("dim"))
            rows.append(row)
        if not rows:
            rows = [Text("  (nothing here)", style=self.style("dim"))]
        return Block(
            self._move_title(),
            self.style("frame_move"),
            rows,
            cursor=self.cursor,
            minimum=MIN_CHOICES,
        )

    def body(self, room: int, columns: int) -> list[Text]:
        right = Text(self.view.rating, style=self.style("warning"))
        head = Block(
            self.title(),
            self.style("frame_fight"),
            [render_turn_order(self.view, self._theme)],
            right=right,
        )
        party, party_optional = render_side(self.view, "party", self._theme)
        foes, foes_optional = render_side(self.view, "enemy", self._theme)
        sides = (
            Block(
                "PARTY",
                self.style("frame_party"),
                party,
                optional=party_optional,
                minimum=len(party) - len(party_optional),  # every member keeps a row
            ),
            Block(
                "FOES",
                self.style("frame_foes"),
                foes,
                optional=foes_optional,
                minimum=len(foes) - len(foes_optional),
            ),
        )
        log = [
            Text("  · ", style=self.style("rule")).append(line, style=self.style("dim"))
            for line in self.log[-LOG_ROWS:]
        ]
        rows: list[Row] = [head, sides]
        if log:
            rows.append(Block("", "", log, minimum=1, rank=-1, bare=True))
        if self.view.taunt:
            rows.append(
                Text(f"  {self.view.taunt}", style=f"italic {self.style('warning')}".strip())
            )
        rows.append(self._move())
        return fit(rows, room, columns, self._theme)

    # --- keys ------------------------------------------------------------------------------

    def _choose(self, choice: FightChoice) -> None:
        if self.waiting or self.over:
            return
        self.set_waiting("…")
        self._picking = asyncio.ensure_future(self._pick(choice.index, self.view.step))

    def bind(self, kb: KeyBindings) -> None:
        @kb.add("enter")
        def _enter(event: KeyPressEvent) -> None:
            if self.over:
                self.close(None)
                return
            shown = self._shown()
            if self.cursor < len(shown):
                self._choose(shown[self.cursor])

        @kb.add("escape")
        def _escape(event: KeyPressEvent) -> None:
            if self.over:
                self.close(None)
            else:
                self.notice = NOT_YET

        for n in range(1, 10):

            @kb.add(str(n))
            def _digit(event: KeyPressEvent, n: int = n) -> None:
                shown = self._shown()
                if 1 <= n <= len(shown):
                    self.cursor = n - 1
                    self._choose(shown[n - 1])

        def step_tab(step: int) -> None:
            if not self.over:
                self.tab = GROUPS[(GROUPS.index(self.tab) + step) % len(GROUPS)]
                self.cursor = 0

        @kb.add("tab")
        @kb.add("right")
        def _next(event: KeyPressEvent) -> None:
            step_tab(1)

        @kb.add("left")
        @kb.add("s-tab")
        def _previous(event: KeyPressEvent) -> None:
            step_tab(-1)

        @kb.add("up")
        def _up(event: KeyPressEvent) -> None:
            self.cursor = max(0, self.cursor - 1)

        @kb.add("down")
        def _down(event: KeyPressEvent) -> None:
            self.cursor = min(max(len(self._shown()) - 1, 0), self.cursor + 1)
