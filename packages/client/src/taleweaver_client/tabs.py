"""The eight tabs the server keeps filled (Stats … Notes), and how a panel's rows are laid
out. The server computes every row; a row with an empty value is a heading."""

TABS = ("stats", "skills", "abilities", "gear", "inventory", "journal", "codex", "notes")
LABELS = {tab: tab.capitalize() for tab in TABS}
TAB_COMMANDS = {"gear": "worn"}  # /gear opens the gear screen; the tab's panel is /worn
