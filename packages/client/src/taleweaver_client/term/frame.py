"""The framing kit: rounded boxes, compact headers, side-by-side blocks, segmented bars and
key hints, as Rich `Text` lines of a given width. Pure: no terminal, no I/O. Every glyph is
one cell wide (no emoji-capable symbols such as crossed swords), so columns line up in any
terminal; with colours off the boxes and glyphs stay, only the styles go."""

import re
from collections.abc import Sequence
from typing import Final

from rich.text import Text

from .theme import Theme

CHOSEN: Final = chr(0x276F)  # a heavy right-pointing angle (built: ruff flags the glyph)
GLYPHS: Final = CHOSEN + "▶★✝♥◆●✓◇❝✚⏎⇥▰▱"
FULL, EMPTY = "▰", "▱"
_RATIO = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")


def _text(value: Text | str, style: str = "") -> Text:
    return value.copy() if isinstance(value, Text) else Text(value, style=style)


def _title_style(style: str) -> str:
    return f"bold {style}" if style else ""  # no colour, no styling at all


def box(
    title: Text | str, lines: Sequence[Text], width: int, style: str, *, right: Text | None = None
) -> list[Text]:
    """`╭─ TITLE ──── right ─╮`, `│ line │` (each padded or cut to fit), `╰────╯`."""
    head = Text("╭─ ", style=style)
    head.append_text(_text(title, _title_style(style)))
    tail = Text("─╮", style=style)
    if right is not None:
        tail = Text(" ", style=style).append_text(right.copy()).append(" ─╮", style=style)
    fill = max(1, width - head.cell_len - 1 - tail.cell_len)
    head.append(" " + "─" * fill, style=style)
    head.append_text(tail)
    head.truncate(width)
    out = [head]
    for line in lines:
        cell = line.copy()
        cell.truncate(max(0, width - 4), pad=True)
        out.append(Text("│ ", style=style).append_text(cell).append(" │", style=style))
    out.append(Text("╰" + "─" * max(0, width - 2) + "╯", style=style))
    return out


def compact(title: Text | str, style: str, width: int, *, right: Text | None = None) -> Text:
    """The short-terminal header: `━ TITLE ━━━━━ right ━`."""
    line = Text("━ ", style=style)
    line.append_text(_text(title, _title_style(style)))
    tail = Text()
    if right is not None:
        tail = Text(" ", style=style).append_text(right.copy()).append(" ━", style=style)
    line.append(" " + "━" * max(1, width - line.cell_len - 1 - tail.cell_len), style=style)
    line.append_text(tail)
    line.truncate(width)
    return line


def side_by_side(
    left: Sequence[Text], right: Sequence[Text], left_width: int, gap: int = 2
) -> list[Text]:
    """Two blocks next to each other; the left one padded to `left_width`."""
    rows = []
    for i in range(max(len(left), len(right))):
        cell = left[i].copy() if i < len(left) else Text()
        cell.truncate(left_width, pad=True)
        cell.append(" " * gap)
        if i < len(right):
            cell.append_text(right[i])
        rows.append(cell)
    return rows


def bar(value: int, maximum: int, width: int, style: str, empty_style: str) -> Text:
    """`▰▰▰▰▱▱`: the filled part in `style`, the rest in `empty_style`."""
    filled = 0 if maximum <= 0 else min(width, max(0, round(value / maximum * width)))
    line = Text(FULL * filled, style=style)
    line.append(EMPTY * (width - filled), style=empty_style)
    return line


def ratio(text: str) -> tuple[int, int] | None:
    """`"30/44"` → `(30, 44)`, for drawing a bar; anything else is shown as text."""
    found = _RATIO.match(text)
    return (int(found[1]), int(found[2])) if found else None


def keys(pairs: Sequence[tuple[str, str]], theme: Theme) -> Text:
    """`↑↓ choose · ⏎ act`: each key bold, the words dim."""
    line = Text()
    for i, (key, what) in enumerate(pairs):
        if i:
            line.append(" · ", style=theme.style("dim"))
        line.append(key, style=theme.style("key"))
        line.append(f" {what}", style=theme.style("dim"))
    return line
