"""The side panel: eight tabs the server keeps filled (Stats … Notes), and a transient view
for any other panel the player asked for (/look, /find, /help…).

The server computes every row; this only lays them out. A row with an empty value is a
heading.
"""

from typing import Any

from rich.text import Text
from taleweaver_protocol import Panel
from textual.widgets import Static

from ..tabs import LABELS, TABS, render_rows

# What Textual makes of Alt+1…8 from terminals without the kitty keyboard protocol (xterm,
# VTE, Windows Terminal send ESC 1…8, which it reads as macOS Option characters).
LEGACY_ALT_DIGITS = (
    "inverted_exclamation_mark",
    "trade_mark_sign",
    "pound_sign",
    "cent_sign",
    "infinity",
    "section_sign",
    "pilcrow_sign",
    "bullet",
)
VIEW = "view"


class SidePanel(Static):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._tabs: dict[str, Panel] = {}
        self._view: Panel | None = None
        self.current = TABS[0]

    def has(self, tab: str) -> bool:
        return tab in self._tabs

    def show(self, panel: Panel) -> bool:
        """Keep `panel`; True when it is now what the side panel shows."""
        if panel.panel in TABS:
            self._tabs[panel.panel] = panel
            visible = self.current == panel.panel
        else:
            self._view, self.current, visible = panel, VIEW, True
        self._redraw()
        return visible

    def select(self, tab: str) -> None:
        self.current, self._view = tab, None
        self._redraw()

    def next_tab(self, step: int) -> str:
        here = TABS.index(self.current) if self.current in TABS else 0
        return TABS[(here + step) % len(TABS)]

    def _redraw(self) -> None:
        if self.current == VIEW and self._view is not None:
            body = Text(self._view.title + "\n", style="bold")
            body.append_text(render_rows(self._view))
        else:
            body = self._tab_bar()
            panel = self._tabs.get(self.current)
            if panel is None:
                body.append("…", style="dim")
            else:
                body.append(panel.title + "\n", style="bold")
                body.append_text(render_rows(panel))
        if self.is_mounted:  # unmounted (unit tests, before compose): drawn on mount
            self.update(body)

    def on_mount(self) -> None:
        self._redraw()

    def _tab_bar(self) -> Text:
        bar = Text()
        for n, tab in enumerate(TABS, 1):
            style = "reverse bold" if tab == self.current else "dim"
            bar.append(f"{n} {LABELS[tab]}", style=style)
            bar.append(" ")
        bar.append("\n")
        return bar
