"""The eight tabs the server keeps filled (Stats … Notes), and how a panel's rows are laid
out. The server computes every row; a row with an empty value is a heading."""

from rich.text import Text
from taleweaver_protocol import Panel

TABS = ("stats", "skills", "abilities", "gear", "inventory", "journal", "codex", "notes")
LABELS = {tab: tab.capitalize() for tab in TABS}
TAB_COMMANDS = {"gear": "worn"}  # /gear opens the gear screen; the tab's panel is /worn


def render_rows(panel: Panel) -> Text:
    """Headings in bold; other rows as `label  value`, labels padded to the widest."""
    width = max((len(label) for label, value in panel.rows if value), default=0)
    text = Text()
    for i, (label, value) in enumerate(panel.rows):
        if i:
            text.append("\n")
        if not value:
            text.append(label, style="bold")
        else:
            text.append(f"{label.ljust(width)}  {value}")
    return text
