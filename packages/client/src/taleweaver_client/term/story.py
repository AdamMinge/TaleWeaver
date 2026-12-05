"""How the story looks when printed into the terminal: each block, the turn rules, the
GM's suggestions and command replies as small cards."""

import re
import zlib
from collections.abc import Callable, Sequence
from io import StringIO

from rich.console import Console, Group, RenderableType
from rich.text import Text
from taleweaver_protocol import Panel, StoryBlock

from .frame import box
from .theme import Theme

PLAYER = "▸ You  "
PREFIX = {"roll": "◇ ", "change": "✚ "}  # one cell each (the old dice emoji was two)
LOSS = ("-", chr(0x2212))  # a change that takes away: red, no gain mark
TONE = {"good": "roll_good", "mixed": "roll_mixed", "bad": "roll_bad"}
PREVIOUSLY = "Previously: "
RULE = "─"


def _join(*styles: str) -> str:
    return " ".join(s for s in styles if s)


def speaker_style(name: str, theme: Theme) -> str:
    """A colour per speaker, the same in every session (crc32, not Python's salted hash)."""
    return theme.speaker(zlib.crc32(name.encode()))


def _style_of(block: StoryBlock, theme: Theme) -> str:
    if block.kind == "roll":
        return theme.style(TONE.get(block.tone or "", ""))
    if block.kind == "change":
        return theme.style("error" if block.text.startswith(LOSS) else "change")
    if block.kind == "system":
        if block.text.startswith(PREVIOUSLY):
            return _join(theme.style("heading"), "italic" if theme.color else "")
        return theme.style("system")
    return theme.style("narration")


def render_block(block: StoryBlock, theme: Theme) -> Text:
    if block.kind == "player":
        return Text(PLAYER + block.text, style=_join(theme.style("player"), theme.style("band")))
    if block.kind == "dialogue" and block.speaker:
        line = Text(f"❝ {block.speaker}  ", style=speaker_style(block.speaker, theme))
        line.append(block.text, style=theme.style("narration"))
        return line
    prefix = PREFIX.get(block.kind, "")
    if block.kind == "change" and block.text.startswith(LOSS):
        prefix = ""
    return Text(prefix + block.text, style=_style_of(block, theme))


def turn_rule(turn: int, width: int, theme: Theme) -> Text:
    """`╶─ turn 12 ───────╴`, as wide as the terminal."""
    head = f"╶{RULE} turn {turn} "
    return Text(head + RULE * max(0, width - len(head) - 1) + "╴", style=theme.style("rule"))


def suggestions_line(suggestions: Sequence[str], theme: Theme) -> Text:
    """One suggestion per line, its number as a keycap (typing it picks the move)."""
    text = Text()
    for i, suggestion in enumerate(suggestions, 1):
        if i > 1:
            text.append("\n")
        text.append(f" {i} ", style=theme.style("keycap"))
        text.append(f" {suggestion}", style=theme.style("suggestion"))
    return text


VALUE_PATTERNS = (
    (re.compile(r"HP (\d+)/(\d+)"), "hp"),
    (re.compile(r"MP \d+/\d+"), "mp"),
)


def styled_value(value: str, theme: Theme, currency: str = "") -> Text:
    """A panel value with HP, MP and money in their colours (the rest as sent)."""
    text = Text(value)
    for pattern, kind in VALUE_PATTERNS:
        for found in pattern.finditer(value):
            style = (
                theme.hp_style(int(found[1]), int(found[2])) if kind == "hp" else theme.style("mp")
            )
            text.stylize(style, found.start(), found.end())
    if currency:
        for found in re.finditer(rf"\b\d+ {re.escape(currency)}\b", value):
            text.stylize(theme.style("gold"), found.start(), found.end())
    return text


def panel_lines(
    panel: Panel, theme: Theme, currency: str = "", wrap: int | None = None
) -> list[Text]:
    """Headings bold in the card colour; `label  value` rows, labels dim and padded to the
    widest, values coloured by what they are. With `wrap`, long values wrap to that width
    under their own column (a note or a codex entry is read in full)."""
    width = max((len(label) for label, value in panel.rows if value), default=0)
    heading = f"bold {theme.style('frame_panel')}".strip() if theme.color else ""
    console = Console(file=StringIO(), width=max(wrap or 0, 10))
    lines = []
    for label, value in panel.rows:
        if not value:
            lines.append(Text(label, style=heading))
            continue
        text = styled_value(value, theme, currency)
        room = max(10, (wrap or 0) - width - 2)
        parts = list(text.wrap(console, room)) if wrap is not None else [text]
        for i, part in enumerate(parts):
            lead = label.ljust(width) if i == 0 else " " * width
            lines.append(Text(f"{lead}  ", style=theme.style("dim")).append_text(part))
    return lines


def card(panel: Panel, theme: Theme, width: int, currency: str = "") -> RenderableType:
    """A command's reply: a box titled with the panel's title, around its rows (long
    values wrap inside it)."""
    outer = max(20, width - 1)
    lines = panel_lines(panel, theme, currency, wrap=outer - 4)
    return Group(*box(panel.title, lines, outer, theme.style("frame_panel")))


class StoryPrinter:
    """Blocks to renderables, with a turn rule wherever the turn changes."""

    def __init__(self, theme: Theme, width_of: Callable[[], int]) -> None:
        self._theme, self._width_of = theme, width_of
        self._turn: int | None = None

    def feed(self, block: StoryBlock) -> list[RenderableType]:
        out: list[RenderableType] = []
        if block.turn is not None and block.turn != self._turn:
            self._turn = block.turn
            out.append(turn_rule(block.turn, self._width_of(), self._theme))
        out.append(render_block(block, self._theme))
        return out
