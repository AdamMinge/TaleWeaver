"""The tab panel under the prompt: Stats … Notes for the hero or a party member, at most a
third of the terminal, scrolled with the arrow keys."""

from prompt_toolkit.formatted_text import StyleAndTextTuples
from rich.text import Text
from taleweaver_protocol import Command, Panel

from ..tabs import LABELS, TAB_COMMANDS, TABS
from .story import panel_lines
from .theme import Theme
from .widgets import fragments

MIN_ROWS = 5
MEMBER_TABS = frozenset({"stats", "skills", "abilities", "gear"})  # these take [who]


def tab_command(tab: str, member: str) -> Command:
    args = [member] if member and tab in MEMBER_TABS else []
    return Command(name=TAB_COMMANDS.get(tab, tab), args=args)


def member_names(party: Panel) -> list[str]:
    """The party panel's members, from rows like `Mira L2` (the hero first)."""
    names = []
    for label, value in party.rows:
        if value:
            name, _, level = label.rpartition(" L")
            names.append(name if name and level.isdigit() else label)
    return names


class TabPanel:
    def __init__(self) -> None:
        self.open = False
        self.tab = TABS[0]
        self.member = ""  # "": the hero
        self.scroll = 0
        self.members: list[str] = []
        self.panels: dict[str, Panel] = {}

    def keep(self, panel: Panel) -> bool:
        """Keep a tab's reply; True when it is the one shown."""
        if panel.panel not in TABS:
            return False
        self.panels[panel.panel] = panel
        return self.open and panel.panel == self.tab

    def select(self, tab: str) -> None:
        self.open, self.tab, self.scroll = True, tab, 0

    def step_tab(self, delta: int) -> None:
        self.select(TABS[(TABS.index(self.tab) + delta) % len(TABS)])

    def step_member(self, delta: int) -> None:
        if not self.members:
            return
        here = self.members.index(self.member) if self.member in self.members else 0
        index = (here + delta) % len(self.members)
        self.member = "" if index == 0 else self.members[index]
        self.panels.clear()  # another member's tabs
        self.scroll = 0

    def scroll_by(self, lines: int) -> None:
        self.scroll = max(0, self.scroll + lines)

    def height(self, rows: int) -> int:
        """The rows it would like (the prompt's budget may give it fewer)."""
        return max(MIN_ROWS, rows // 3)

    def fragments(
        self, rows: int, columns: int, theme: Theme, height: int | None = None
    ) -> StyleAndTextTuples:
        """The tab bar, then the tab's rows: `height` lines in all (default: `height(rows)`)."""
        bar = Text()
        for tab in TABS:
            here = tab == self.tab
            style = theme.style("chosen") if here else theme.style("dim")
            label = f"[{LABELS[tab]}]" if here and not theme.color else f" {LABELS[tab]} "
            bar.append(label, style=style)  # without colour, brackets mark the open tab
        if self.member:
            bar.append(f"  {self.member}", style=theme.style("gold"))
        panel = self.panels.get(self.tab)
        body = panel_lines(panel, theme) if panel and panel.rows else [Text("…")]
        room = (self.height(rows) if height is None else height) - 1
        self.scroll = min(self.scroll, max(0, len(body) - room))
        out = fragments(bar)
        for line in body[self.scroll : self.scroll + max(room, 0)]:
            out.append(("", "\n"))
            cut = line.copy()
            cut.truncate(max(columns - 1, 10))
            out.extend(fragments(cut))
        return out
