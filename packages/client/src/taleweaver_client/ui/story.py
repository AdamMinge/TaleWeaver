"""How each kind of story block looks on screen."""

import zlib

from rich.text import Text
from taleweaver_protocol import StoryBlock

SPEAKER_COLOURS = ("cyan", "magenta", "green", "yellow", "bright_blue", "bright_red")
PREFIX = {"player": "▸ ", "roll": "🎲 ", "change": "◆ "}
STYLE = {"player": "bold", "system": "dim italic", "roll": "", "change": "", "narration": ""}


def speaker_style(speaker: str) -> str:
    """A colour per speaker, the same in every session (crc32, not Python's salted hash)."""
    return f"bold {SPEAKER_COLOURS[zlib.crc32(speaker.encode()) % len(SPEAKER_COLOURS)]}"


def render_block(block: StoryBlock) -> Text:
    if block.kind == "dialogue" and block.speaker:
        line = Text(f"{block.speaker}: ", style=speaker_style(block.speaker))
        line.append(block.text)
        return line
    return Text(PREFIX.get(block.kind, "") + block.text, style=STYLE.get(block.kind, ""))
