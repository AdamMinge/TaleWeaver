"""The framing kit: rounded boxes, compact headers, side-by-side blocks, segmented bars and
key hints, as Rich `Text` lines of a given width. Pure: no terminal, no I/O. Every glyph is
one cell wide (no emoji-capable symbols such as crossed swords), so columns line up in any
terminal; with colours off the boxes and glyphs stay, only the styles go."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from rich.text import Text

from .theme import Theme
from .widgets import window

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
        room = max(0, width - head.cell_len - 6)  # the right text gives way first
        shown = right.copy()
        shown.truncate(room)
        tail = (
            Text(" ", style=style).append_text(shown).append(" ─╮", style=style)
            if shown.plain
            else tail
        )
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


# --- fitting a screen's blocks into its rows -------------------------------------------------

WIDE: Final = 76  # from this width a pair of blocks sits side by side


@dataclass(frozen=True)
class Block:
    """A section of a screen: a box when framed, a `━ TITLE` header when compact."""

    title: Text | str
    style: str
    lines: Sequence[Text]
    right: Text | None = None
    cursor: int | None = None  # a line to keep in view when the block is windowed
    minimum: int = 1  # lines it may shrink to
    optional: frozenset[int] = frozenset()  # lines given up before any list shrinks
    rank: int = 0  # lower ranks give up rows first (a fight's log: -1)
    bare: bool = False  # drawn as plain lines, no box or header (a fight's log)


Row = Block | tuple[Block, Block] | Text


@dataclass
class _Shown:
    """How much of a block is drawn: optional lines kept or dropped, and how many rows."""

    block: Block
    keep_optional: bool = True
    rows: int = 0

    def lines(self) -> list[Text]:
        kept = [
            (i, line)
            for i, line in enumerate(self.block.lines)
            if self.keep_optional or i not in self.block.optional
        ]
        at = next((n for n, (i, _) in enumerate(kept) if i == self.block.cursor), None)
        if self.block.bare and at is None:
            at = len(kept) - 1  # a log keeps its newest lines
        span = window(len(kept), at or 0, max(self.rows, 0)) if kept else range(0)
        return [kept[n][1] for n in span]

    def available(self) -> int:
        return sum(
            1
            for i in range(len(self.block.lines))
            if self.keep_optional or i not in self.block.optional
        )


def fit(rows: Sequence[Row], room: int, width: int, theme: Theme) -> list[Text]:
    """The screen's rows: framed if every block fits at its minimum, else compact; rows are
    given up by the log first (rank < 0), then optional lines, then lists (lowest rank
    first), and the result never exceeds `room` rows or `width` cells."""
    items: list[Text | list[_Shown]] = []
    for row in rows:
        if isinstance(row, Text):
            items.append(row)
        elif isinstance(row, Block):
            items.append([_Shown(row)])
        elif width >= WIDE:
            items.append([_Shown(row[0]), _Shown(row[1])])
        else:
            items += [[_Shown(row[0])], [_Shown(row[1])]]
    for framed in (True, False):
        shown = [s for item in items if isinstance(item, list) for s in item]
        for s in shown:
            s.keep_optional = True  # first: available() reads it
            s.rows = s.available()
        while _height(items, framed) > room and _shrink(shown):
            pass
        if _height(items, framed) <= room:
            return _draw(items, framed, width)
    # Even compact at the minimums is too tall (a tiny terminal): blocks without a cursor
    # give up rows next, and what still doesn't fit goes from the top, so the cursor's list
    # and the lines under it (a notice, a basket) stay.
    while _height(items, False) > room and _squeeze(shown):
        pass
    drawn = _draw(items, False, width)
    return drawn[-room:] if room > 0 else []


def _height(items: Sequence[Text | list[_Shown]], framed: bool) -> int:
    def border(s: _Shown) -> int:
        return 0 if s.block.bare else 2 if framed else 1

    return sum(1 if isinstance(i, Text) else max(border(s) + s.rows for s in i) for i in items)


def _shrink(shown: list[_Shown]) -> bool:
    """Give up one row, in the design's order; False when nothing can shrink further."""
    for s in sorted((s for s in shown if s.block.rank < 0), key=lambda s: s.block.rank):
        if s.rows > s.block.minimum:
            s.rows -= 1
            return True
    for s in shown:
        if s.keep_optional and s.block.optional:
            s.keep_optional = False  # first: available() reads it
            s.rows = min(s.rows, s.available())
            return True
    # Then the list showing the most rows gives one up (a long list shrinks before a short
    # one, and the taller side of a pair before the side that doesn't set its height).
    open_ = [s for s in shown if s.rows > s.block.minimum]
    if open_:
        tallest = max(open_, key=lambda s: (s.rows, -s.block.rank))
        tallest.rows -= 1
        return True
    return False


def _squeeze(shown: list[_Shown]) -> bool:
    """Below the minimums: a row from a block with no cursor (the lowest rank first)."""
    for s in sorted(shown, key=lambda s: s.block.rank):
        if s.block.cursor is None and s.rows > 0:
            s.rows -= 1
            return True
    return False


def _draw(items: Sequence[Text | list[_Shown]], framed: bool, width: int) -> list[Text]:
    out: list[Text] = []
    for item in items:
        if isinstance(item, Text):
            line = item.copy()
            line.truncate(width)
            out.append(line)
        elif len(item) == 1:
            out += _block(item[0], width, framed)
        else:
            left_width = (width - 2) // 2
            height = max(s.rows for s in item)  # both boxes end on the same line
            left = _block(item[0], left_width, framed, height)
            right = _block(item[1], width - 2 - left_width, framed, height)
            out += side_by_side(left, right, left_width)
    return out


def _block(shown: _Shown, width: int, framed: bool, height: int | None = None) -> list[Text]:
    b, lines = shown.block, shown.lines()
    if framed and height is not None and not b.bare:
        lines = lines + [Text("")] * (height - len(lines))  # a pair's shorter box, padded
    if b.bare:
        return [_cut(line, width) for line in lines]
    if framed:
        drawn = box(b.title, lines, width, b.style, right=b.right)
        rows = 2 + (shown.rows if height is None else max(height, shown.rows))
        return drawn + [Text(" " * width)] * (rows - len(drawn))
    return [compact(b.title, b.style, width, right=b.right), *(_cut(line, width) for line in lines)]


def _cut(line: Text, width: int) -> Text:
    cut = line.copy()
    cut.truncate(width)
    return cut
