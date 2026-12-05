"""The fight screen: the server's `FightView` drawn as it comes, and the player's pick.
The client works nothing out: choices are the server's labels; a pick sends the choice's
index and the view's step, and waits for the next view (or an error)."""

from collections.abc import Awaitable, Callable
from typing import ClassVar

from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from rich.text import Text
from taleweaver_protocol import FightChoice, FightView

from ..frame import Block, Row, bar, fit, keys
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
        name = Text(c.name, style=theme.style("heading"))
        name.truncate(NAME, pad=True)  # by cells: wide names keep the bars in one column
        line.append_text(name).append(" ")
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


def group_actions(choices: list[FightChoice]) -> list[list[FightChoice]]:
    """Choices of one action together, in the order the server sent them; a choice without
    an action (a server before 1.10) is an action of its own."""
    groups: dict[str, list[FightChoice]] = {}
    for choice in choices:
        groups.setdefault(choice.action or f"#{choice.index}", []).append(choice)
    return list(groups.values())


def _key(group: list[FightChoice]) -> str:
    return group[0].action or f"#{group[0].index}"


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
        self.aiming: str | None = None  # the action whose targets are shown (step two)
        self.target = 0  # the cursor among those targets
        self.log: list[str] = []
        self._log_step, self._log_count = -1, 0
        self._ended = ""  # the fight ended unseen (while away): this instead of an outcome
        self._take_log(view)

    # --- what play tells it ------------------------------------------------------------

    def update_view(self, view: FightView) -> None:
        if view.step != self.view.step:
            self.aiming = None  # a new turn starts at the actions
        self._ended = ""  # the fight goes on after all (a reconnect's late status line)
        self._take_log(view)
        super().update_view(view)
        if not self._shown():
            self.tab = "actions"
        self.cursor = min(self.cursor, max(len(self._actions()) - 1, 0))
        if self.aiming is not None and not self._targets():
            self.aiming = None  # its action is gone (the next step, a reconnect)
        self.target = min(self.target, max(len(self._targets()) - 1, 0))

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

    def _actions(self) -> list[list[FightChoice]]:
        return group_actions(self._shown())

    def _targets(self) -> list[FightChoice]:
        if self.aiming is None:
            return []
        groups = group_actions(self.view.choices)
        return next((g for g in groups if _key(g) == self.aiming), [])

    def title(self) -> str:
        return "FIGHT"

    def hint(self) -> Text:
        if self.over:
            return keys([("⏎", "continue")], self._theme)
        if self.aiming is not None:
            return keys(
                [("↑↓", "target"), ("⏎", "act"), ("1-9", "pick"), ("Esc", "back")], self._theme
            )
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
        if self._targets():
            return self._aim()
        rows = []
        for i, group in enumerate(self._actions()):
            first = group[0]
            here = i == self.cursor
            name = (first.action_label or first.label) + (f" {NEXT}" if len(group) > 1 else "")
            row = self.mark(here)
            row.append(f"{i + 1}  ", style=self.style("dim"))
            row.append(name.ljust(LABEL), style="bold" if here and self._theme.color else "")
            if first.detail:
                row.append(f"  {first.detail}", style=self.style("dim"))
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

    def _aim(self) -> Block:
        """Step two: whom the chosen action is for, each target with its HP when it's one."""
        targets = self._targets()
        by_id = {c.id: c for c in self.view.combatants}
        by_name = {c.name: c for c in self.view.combatants}  # a server before target_id
        rows = []
        for i, choice in enumerate(targets):
            here = i == self.target
            row = self.mark(here)
            row.append(f"{i + 1}  ", style=self.style("dim"))
            name = Text(
                choice.target or choice.label, style="bold" if here and self._theme.color else ""
            )
            name.truncate(NAME, pad=True)  # by cells: wide names keep the bars in line
            row.append_text(name)
            who = by_id.get(choice.target_id) if choice.target_id else by_name.get(choice.target)
            if who is not None and not who.alive:
                row.append("  fallen", style=self.style("dim"))
            elif who is not None:
                hp = self._theme.hp_style(who.hp, who.max_hp)
                row.append(" ♥ ", style=hp)
                row.append_text(bar(who.hp, who.max_hp, BAR, hp, self.style("rule")))
                row.append(f" {who.hp}/{who.max_hp}", style=hp)
            rows.append(row)
        action = targets[0].action_label or targets[0].label
        title = Text(f"{action} → whom?", style=self.style("frame_move"))
        return Block(title, self.style("frame_move"), rows, cursor=self.target, minimum=MIN_CHOICES)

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
        self.aiming = None  # the pick is made: the next view starts at the actions
        self.dispatch(lambda: self._pick(choice.index, self.view.step))

    def _act(self, index: int) -> None:
        """An action with one choice is picked at once; with several, its targets open."""
        if self.waiting or self.over:
            return
        actions = self._actions()
        if index >= len(actions):
            return
        group = actions[index]
        if len(group) == 1:
            self._choose(group[0])
        else:
            self.aiming, self.target = _key(group), 0

    def bind(self, kb: KeyBindings) -> None:
        @kb.add("enter")
        def _enter(event: KeyPressEvent) -> None:
            if self.over:
                self.close(None)
                return
            targets = self._targets()
            if targets:
                if self.target < len(targets):
                    self._choose(targets[self.target])
                return
            self._act(self.cursor)

        @kb.add("escape")
        def _escape(event: KeyPressEvent) -> None:
            if self.over:
                self.close(None)
            elif self.aiming is not None:
                self.aiming = None  # back to the actions
            else:
                self.notice = NOT_YET

        for n in range(1, 10):

            @kb.add(str(n))
            def _digit(event: KeyPressEvent, n: int = n) -> None:
                if self.waiting or self.over:
                    return  # a pick is in flight: nothing moves
                targets = self._targets()
                if targets:
                    if n <= len(targets):
                        self.target = n - 1
                        self._choose(targets[n - 1])
                elif n <= len(self._actions()):
                    self.cursor = n - 1
                    self._act(n - 1)

        def step_tab(step: int) -> None:
            if self.aiming is not None:
                self.aiming = None  # Tab, like Esc, goes back to the actions
                return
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
            if self.aiming is not None:
                self.target = max(0, self.target - 1)
            else:
                self.cursor = max(0, self.cursor - 1)

        @kb.add("down")
        def _down(event: KeyPressEvent) -> None:
            if self.aiming is not None:
                self.target = min(max(len(self._targets()) - 1, 0), self.target + 1)
            else:
                self.cursor = min(max(len(self._actions()) - 1, 0), self.cursor + 1)
