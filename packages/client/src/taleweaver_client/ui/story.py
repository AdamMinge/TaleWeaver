"""How each kind of story block looks on screen."""

import zlib

from rich.text import Text
from taleweaver_protocol import StoryBlock

SPEAKER_COLOURS = ("cyan", "magenta", "green", "yellow", "bright_blue", "bright_red")
PREFIX = {"player": "▸ ", "roll": "🎲 ", "change": "◆ "}
STYLE = {"player": "bold", "system": "dim italic", "roll": "", "change": "cyan", "narration": ""}
TONE_STYLE = {"good": "green", "mixed": "yellow", "bad": "red"}  # how a roll went


def speaker_style(speaker: str) -> str:
    """A colour per speaker, the same in every session (crc32, not Python's salted hash)."""
    return f"bold {SPEAKER_COLOURS[zlib.crc32(speaker.encode()) % len(SPEAKER_COLOURS)]}"


def render_block(block: StoryBlock) -> Text:
    if block.kind == "dialogue" and block.speaker:
        line = Text(f"{block.speaker}: ", style=speaker_style(block.speaker))
        line.append(block.text)
        return line
    style = STYLE.get(block.kind, "")
    if block.kind == "roll" and block.tone is not None:
        style = TONE_STYLE[block.tone]
    return Text(PREFIX.get(block.kind, "") + block.text, style=style)
