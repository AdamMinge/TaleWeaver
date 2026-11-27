"""The status bar: the hero at a glance, as the server last reported it."""

from rich.text import Text
from taleweaver_protocol import StatusLine

SEPARATOR = " · "
LOW_HP_FRACTION = 4  # HP at a quarter or less shows red


def render_status(status: StatusLine | None, title: str, extra: str = "") -> Text:
    """`Mira L2 · HP 40/44 · MP 11/11 · 50 gold · Day 3, 19:00 · Wendt`, then any extra
    (connecting, thinking…); just the game's title until the server has said more."""
    if status is None:
        return Text(SEPARATOR.join(p for p in (title, extra) if p))
    low = status.hp * LOW_HP_FRACTION <= status.max_hp
    parts: list[tuple[str, str]] = [
        (f"{status.hero} L{status.level}", "bold"),
        (f"HP {status.hp}/{status.max_hp}", "bold red" if low else ""),
        (f"MP {status.mp}/{status.max_mp}", "blue" if status.mp == 0 else ""),
        (f"{status.coins} {status.currency}", ""),
        (f"Day {status.day}, {status.hour:02d}:00", ""),
    ]
    if status.place:
        parts.append((status.place, ""))
    if extra:
        parts.append((extra, "italic"))
    text = Text()
    for i, (part, style) in enumerate(parts):
        if i:
            text.append(SEPARATOR)
        text.append(part, style=style)
    return text
