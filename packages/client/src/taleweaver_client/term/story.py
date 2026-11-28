"""How the story looks when printed into the terminal: each block, the turn rules, the
GM's suggestions and command replies as small cards."""

import zlib
from collections.abc import Callable, Sequence

from rich.console import Group, RenderableType
from rich.text import Text
from taleweaver_protocol import Panel, StoryBlock

from .theme import Theme

PLAYER = "▸ You  "
PREFIX = {"roll": "🎲 ", "change": "◆ "}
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
        return theme.style("change")
    if block.kind == "system":
        if block.text.startswith(PREVIOUSLY):
            return _join(theme.style("heading"), "italic" if theme.color else "")
        return theme.style("system")
    return theme.style("narration")


def render_block(block: StoryBlock, theme: Theme) -> Text:
    if block.kind == "player":
        return Text(PLAYER + block.text, style=_join(theme.style("player"), theme.style("band")))
    if block.kind == "dialogue" and block.speaker:
        line = Text(f"{block.speaker}: ", style=speaker_style(block.speaker, theme))
        line.append(block.text, style=theme.style("narration"))
        return line
    return Text(PREFIX.get(block.kind, "") + block.text, style=_style_of(block, theme))


def turn_rule(turn: int, width: int, theme: Theme) -> Text:
    head = f"{RULE * 2} Turn {turn} "
    return Text(head + RULE * max(0, width - len(head)), style=theme.style("rule"))


def suggestions_line(suggestions: Sequence[str], theme: Theme) -> Text:
    return Text(
        "  " + "   ".join(f"{i}) {s}" for i, s in enumerate(suggestions, 1)),
        style=theme.style("suggestion"),
    )


def card(panel: Panel, theme: Theme, width: int) -> RenderableType:
    """A command's reply: a rule carrying the title, then the rows (headings bold, labels
    padded to the widest)."""
    head = f"{RULE * 2} {panel.title} "
    title = Text(head, style=theme.style("title"))
    title.append(RULE * max(0, width - len(head)), style=theme.style("rule"))
    label_width = max((len(label) for label, value in panel.rows if value), default=0)
    lines: list[RenderableType] = [title]
    for label, value in panel.rows:
        if not value:
            lines.append(Text(label, style=theme.style("heading")))
        else:
            row = Text(label.ljust(label_width), style=theme.style("dim"))
            row.append(f"  {value}")
            lines.append(row)
    return Group(*lines)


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
