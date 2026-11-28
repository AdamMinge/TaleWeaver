"""The fight screen: the server's `FightView` drawn as it comes, and the player's pick.
The client works nothing out: choices are the server's labels; a pick sends the choice's
index and the view's step, and waits for the next view (or an error)."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import FightChoice, FightView

from ..io import TermIO
from ..theme import Theme
from ..widgets import window
from .base import WIDE, InlineScreen

GROUPS = ("actions", "abilities", "items")
GROUP_LABELS = {"actions": "Actions", "abilities": "Abilities", "items": "Items"}
OUTCOMES = {"victory": "Victory", "defeat": "Defeat", "fled": "You got away"}
CONTINUE = "Enter: continue"
NOT_YET = "Finish the fight first."
BAR = 10
LOG_ROWS = 4
MIN_CHOICES = 3
SIDE_STYLE = {"party": "hp_ok", "enemy": "error"}
NEXT = chr(0x203A)  # the turn order's small angle

Pick = Callable[[int, int], Awaitable[None]]  # (choice index, view step)


def hp_bar(hp: int, max_hp: int, width: int = BAR) -> str:
    """`█` for what's left, `░` for the rest; one `█` at least while alive."""
    filled = 0 if hp <= 0 else max(1, min(width, hp * width // max(max_hp, 1)))
    return "█" * filled + "░" * (width - filled)


def render_turn_order(view: FightView, theme: Theme) -> Text:
    sides = {c.id: c.side for c in view.combatants}
    text = Text("Turn order  ", style=theme.style("heading"))
    for i, name in enumerate(view.next_up):
        if i:
            text.append(f" {NEXT} ", style=theme.style("dim"))
        if i == 0 and view.actor and name == view.actor:
            text.append(f"▶{name}", style="bold reverse")
            continue
        side = sides.get(view.turn_order[i], "") if i < len(view.turn_order) else ""
        text.append(name, style=theme.style(SIDE_STYLE.get(side, "")))
    return text


def render_side(view: FightView, side: str, theme: Theme) -> Text:
    """One block per combatant on `side`: name, HP bar and numbers; statuses and what's
    known of them below."""
    text = Text()
    for c in (c for c in view.combatants if c.side == side):
        if text:
            text.append("\n")
        block = Text(c.name + (" ★" if c.boss else ""), style="bold")
        if c.alive:
            block.append(f"  {hp_bar(c.hp, c.max_hp)}", style=theme.style(SIDE_STYLE[side]))
            block.append(f"  HP {c.hp}/{c.max_hp}")
            if c.max_mp > 0:
                block.append(f"  MP {c.mp}/{c.max_mp}", style=theme.style("mp"))
        else:
            block.append("  down")
            block.stylize(theme.style("dim"))
        notes = [f"[{', '.join(c.statuses)}]"] if c.statuses else []
        notes += c.known
        if notes:
            block.append("\n  " + "  ".join(notes), style=theme.style("dim"))
        text.append_text(block)
    return text


def group_choices(view: FightView) -> dict[str, list[FightChoice]]:
    return {g: [c for c in view.choices if c.group == g] for g in GROUPS}


def _lines(text: Text) -> list[Text]:
    return list(text.split("\n")) if text.plain else []


class FightScreen(InlineScreen):
    kind: ClassVar[str] = "fight"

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
        return f"⚔ Fight · {self.view.rating}"

    def hint(self) -> str:
        if self.over:
            return "Enter continue"
        return "↑↓ choose · Enter act · Tab ←→ actions/abilities/items · 1-9 pick"

    def _tab_bar(self) -> Text:
        if self.over:
            banner = self._ended or OUTCOMES.get(self.view.outcome, self.view.outcome)
            return Text(banner, style="bold reverse").append(f"  {CONTINUE}", style="bold")
        bar = Text(f"{self.view.actor}: " if self.view.actor else "", style="bold")
        for i, group in enumerate(GROUPS):
            if i:
                bar.append(" · ", style=self.style("dim"))
            bar.append(GROUP_LABELS[group], style="reverse bold" if group == self.tab else "")
        return bar

    def _sides(self, columns: int) -> list[Text]:
        party = _lines(render_side(self.view, "party", self._theme))
        foes = _lines(render_side(self.view, "enemy", self._theme))
        if columns < WIDE:
            return party + foes
        half = (columns - 2) // 2
        rows = []
        for i in range(max(len(party), len(foes))):
            left = party[i].copy() if i < len(party) else Text()
            left.truncate(half, pad=True)
            right = foes[i] if i < len(foes) else Text()
            rows.append(Text.assemble(left, "  ", right))
        return rows

    def body(self, room: int, columns: int) -> list[Text]:
        head = [Text(self.view.taunt, style="italic")] if self.view.taunt else []
        head.append(render_turn_order(self.view, self._theme))
        shown = [] if self.over else self._shown()
        choices_room = 0 if self.over else min(max(len(shown), 1), max(MIN_CHOICES, room // 3))
        left = max(0, room - len(head) - 1 - choices_room)  # the tab bar
        log_rows = min(len(self.log), LOG_ROWS, left // 3)
        sides = self._sides(columns)[: max(0, left - log_rows)]
        log = (
            [Text(line, style=self.style("dim")) for line in self.log[-log_rows:]]
            if log_rows
            else []
        )
        out = [*head, *sides, *log, self._tab_bar()]
        if not self.over:
            if not shown:
                out.append(Text("  (nothing here)", style=self.style("dim")))
            for i in window(len(shown), self.cursor, choices_room):
                choice = shown[i]
                row = Text(f"{i + 1}. {choice.label}")
                if choice.detail:
                    row.append(f"  {choice.detail}", style=self.style("dim"))
                if i == self.cursor:
                    row.stylize("reverse")
                out.append(row)
        return out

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
