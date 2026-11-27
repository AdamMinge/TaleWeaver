"""The fight screen: the server's `FightView` drawn as it comes, and the player's pick.

The client works nothing out. Choices are the server's numbered labels; a pick sends the
choice's index and the view's step, and waits for the next view (or an error).
"""

from collections.abc import Awaitable, Callable
from typing import ClassVar

from rich.text import Text
from taleweaver_protocol import FightChoice, FightView
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.events import Resize
from textual.screen import Screen
from textual.widgets import OptionList, RichLog, Static
from textual.widgets.option_list import Option

GROUPS = ("actions", "abilities", "items")
GROUP_LABELS = {"actions": "Actions", "abilities": "Abilities", "items": "Items"}
OUTCOMES = {"victory": "Victory", "defeat": "Defeat", "fled": "You got away"}
CONTINUE = "Enter: continue"
NOT_YET = "Finish the fight first."
HELP = "↑↓ choose · Enter act · Tab ←→ actions/abilities/items · 1\u20139 pick"
BAR = 10
WIDE = 100  # below this the party and the foes stack
SIDE_STYLE = {"party": "cyan", "enemy": "red"}

Pick = Callable[[int, int], Awaitable[None]]  # (choice index, view step)


def hp_bar(hp: int, max_hp: int, width: int = BAR) -> str:
    """`█` for what's left, `░` for the rest; one `█` at least while alive."""
    filled = 0 if hp <= 0 else max(1, min(width, hp * width // max(max_hp, 1)))
    return "█" * filled + "░" * (width - filled)


def render_turn_order(view: FightView) -> Text:
    sides = {c.id: c.side for c in view.combatants}
    text = Text("Turn order  ", style="bold")
    for i, name in enumerate(view.next_up):
        if i:
            text.append(" \u203a ", style="dim")
        if i == 0 and view.actor and name == view.actor:
            text.append(f"▶{name}", style="bold reverse")
            continue
        side = sides.get(view.turn_order[i], "") if i < len(view.turn_order) else ""
        text.append(name, style=SIDE_STYLE.get(side, ""))
    return text


def render_side(view: FightView, side: str) -> Text:
    """One block per combatant on `side`: name, HP bar and numbers; statuses and what's
    known of them below."""
    text = Text()
    for c in (c for c in view.combatants if c.side == side):
        if text:
            text.append("\n")
        block = Text(c.name + (" ★" if c.boss else ""), style="bold")
        if c.alive:
            block.append(f"  {hp_bar(c.hp, c.max_hp)}", style=SIDE_STYLE[side])
            block.append(f"  HP {c.hp}/{c.max_hp}")
            if c.max_mp > 0:
                block.append(f"  MP {c.mp}/{c.max_mp}")
        else:
            block.append("  down")
            block.stylize("dim")
        notes = [f"[{', '.join(c.statuses)}]"] if c.statuses else []
        notes += c.known
        if notes:
            block.append("\n  " + "  ".join(notes), style="dim")
        text.append_text(block)
    return text


def group_choices(view: FightView) -> dict[str, list[FightChoice]]:
    return {g: [c for c in view.choices if c.group == g] for g in GROUPS}


def _option(choice: FightChoice) -> Option:
    label = Text(choice.label)
    if choice.detail:
        label.append(f"  {choice.detail}", style="dim")
    return Option(label)


class FightScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("tab", "step_tab(1)", "Next tab", show=False, priority=True),
        Binding("right", "step_tab(1)", "Next tab", show=False, priority=True),
        Binding("left", "step_tab(-1)", "Previous tab", show=False, priority=True),
        Binding("enter", "enter", "Act", show=False, priority=True),
        Binding("escape", "escape", "Back", show=False, priority=True),
        *(Binding(str(n), f"digit({n})", show=False, priority=True) for n in range(1, 10)),
    ]
    DEFAULT_CSS = """
    FightScreen { padding: 0 1; }
    #header { height: auto; }
    #order { height: 1; }
    #sides { height: 1fr; min-height: 3; }
    #sides.narrow { layout: vertical; }
    #party-box, #foes-box { width: 1fr; height: 1fr; }
    #log { height: 4; min-height: 2; border-top: solid $accent; }
    #tabs { height: 1; }
    #choices { height: auto; max-height: 7; }
    #notice { height: 1; }
    #help { height: 1; color: $text-muted; }
    """

    def __init__(self, view: FightView, pick: Pick) -> None:
        super().__init__()
        self._view = view
        self._pick = pick
        self.tab = "actions"
        self._waiting = False
        self._log_step = -1  # the step whose log lines have been taken
        self._log_count = 0  # how many of that step's lines
        self._unwritten: list[str] = []  # taken, not yet on screen (before mounting)
        self._ended = ""  # the fight ended unseen (while away): this instead of an outcome
        self._take_log(view)

    def compose(self) -> ComposeResult:
        yield Static("", id="header")
        yield Static("", id="order")
        with Horizontal(id="sides"):
            with VerticalScroll(id="party-box"):
                yield Static("", id="party")
            with VerticalScroll(id="foes-box"):
                yield Static("", id="foes")
        yield RichLog(id="log", wrap=True, markup=False)
        yield Static("", id="tabs")
        yield OptionList(id="choices")
        yield Static("", id="notice")
        yield Static(HELP, id="help")

    def on_mount(self) -> None:
        self._draw()
        self.query_one("#choices", OptionList).focus()

    def on_resize(self, event: Resize) -> None:
        self.query_one("#sides").set_class(event.size.width < WIDE, "narrow")

    # --- what the play screen tells it ------------------------------------------------

    def end(self, text: str) -> None:
        """The fight ended while the player was away: say so; Enter closes the screen."""
        self._ended = text
        self._waiting = False
        if self.is_mounted:
            self._draw()

    def update_view(self, view: FightView) -> None:
        self._view = view
        self._ended = ""  # the fight goes on after all (a reconnect's late status line)
        self._take_log(view)
        self._waiting = False
        self._notice("")
        if not self._shown():
            self.tab = "actions"
        if self.is_mounted:
            self._draw()

    def show_error(self, text: str) -> None:
        self._waiting = False
        self._notice(text, "red")

    def set_waiting(self, text: str = "…") -> None:
        self._waiting = True
        self._notice(text, "dim")

    # --- drawing ----------------------------------------------------------------------

    @property
    def _over(self) -> bool:
        return bool(self._view.outcome or self._ended)

    def _shown(self) -> list[FightChoice]:
        return group_choices(self._view)[self.tab]

    def _draw(self) -> None:
        view = self._view
        header = Text(f"⚔ Fight · {view.rating}", style="bold")
        if view.taunt:
            header.append(f"\n{view.taunt}", style="italic")
        self.query_one("#header", Static).update(header)
        self.query_one("#order", Static).update(render_turn_order(view))
        self.query_one("#party", Static).update(render_side(view, "party"))
        self.query_one("#foes", Static).update(render_side(view, "enemy"))
        self._write_log()
        choices = self.query_one("#choices", OptionList)
        if self._over:
            banner = self._ended or OUTCOMES.get(view.outcome, view.outcome)
            self.query_one("#tabs", Static).update(
                Text(banner, style="bold reverse").append(f"  {CONTINUE}", style="bold")
            )
            choices.display = False
            return
        choices.display = True
        self._draw_choices()

    def _take_log(self, view: FightView) -> None:
        """The view's log lines not taken yet: a view of the same step (a reconnect) repeats
        what was shown; a new step's lines are all new."""
        if view.step != self._log_step:
            self._log_step, self._log_count = view.step, 0
        self._unwritten += view.log[self._log_count :]
        self._log_count = max(self._log_count, len(view.log))

    def _write_log(self) -> None:
        log = self.query_one("#log", RichLog)
        for line in self._unwritten:
            log.write(Text(line))
        self._unwritten = []

    def _tab_bar(self) -> Text:
        bar = Text(f"{self._view.actor}: " if self._view.actor else "", style="bold")
        for i, group in enumerate(GROUPS):
            if i:
                bar.append(" · ", style="dim")
            bar.append(GROUP_LABELS[group], style="reverse bold" if group == self.tab else "")
        return bar

    def _notice(self, text: str, style: str = "") -> None:
        if self.is_mounted:
            self.query_one("#notice", Static).update(Text(text, style=style))

    # --- keys -------------------------------------------------------------------------

    def _choose(self, choice: FightChoice) -> None:
        if self._waiting or self._over:
            return
        self.set_waiting()
        self.run_worker(self._pick(choice.index, self._view.step), exclusive=False)

    def action_enter(self) -> None:
        if self._over:
            self.dismiss()
            return
        shown = self._shown()
        highlighted = self.query_one("#choices", OptionList).highlighted
        if highlighted is not None and highlighted < len(shown):
            self._choose(shown[highlighted])

    def action_digit(self, n: int) -> None:
        shown = self._shown()
        if 1 <= n <= len(shown):
            self._choose(shown[n - 1])

    def action_step_tab(self, step: int) -> None:
        if self._over:
            return
        self.tab = GROUPS[(GROUPS.index(self.tab) + step) % len(GROUPS)]
        if self.is_mounted:
            self._draw_choices()

    def _draw_choices(self) -> None:
        self.query_one("#tabs", Static).update(self._tab_bar())
        choices = self.query_one("#choices", OptionList)
        choices.clear_options()
        shown = self._shown()
        if shown:
            choices.add_options([_option(c) for c in shown])
            choices.highlighted = 0
        else:
            choices.add_option(Option(Text("(nothing here)", style="dim"), disabled=True))

    def action_escape(self) -> None:
        if self._over:
            self.dismiss()
        else:
            self._notice(NOT_YET, "yellow")
