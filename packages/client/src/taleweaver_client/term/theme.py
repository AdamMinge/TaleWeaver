"""Every colour the inline client draws with, in one place.

Two palettes, dark (the default) and light (the same hues, darker); `NO_COLOR` or
`--no-color` keeps every marker and the layout but no style at all.
"""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    gold: str
    green: str
    red: str
    blue: str
    purple: str
    cyan: str
    orange: str
    dim: str
    rule: str
    narration: str  # "": the terminal's own foreground
    band: str  # behind the player's own line
    speakers: tuple[str, ...]


DARK = Palette(
    gold="#e5c07b",
    green="#98c379",
    red="#e06c75",
    blue="#61afef",
    purple="#c678dd",
    cyan="#56b6c2",
    orange="#d19a66",
    dim="#808080",
    rule="#585858",
    narration="#d8cfb8",
    band="on grey23",
    speakers=("#e5c07b", "#98c379", "#61afef", "#c678dd", "#e06c75", "#56b6c2", "#d19a66"),
)
LIGHT = Palette(
    gold="#986801",
    green="#50a14f",
    red="#e45649",
    blue="#4078f2",
    purple="#a626a4",
    cyan="#0184bc",
    orange="#c18401",
    dim="#696c77",
    rule="#a0a1a7",
    narration="",
    band="on #e5e5e6",
    speakers=("#986801", "#50a14f", "#4078f2", "#a626a4", "#e45649", "#0184bc", "#c18401"),
)
PALETTES = {"dark": DARK, "light": LIGHT}


def _styles(p: Palette) -> dict[str, str]:
    return {
        "player": "bold",
        "band": p.band,
        "narration": p.narration,
        "system": f"italic {p.dim}",
        "notice": f"italic {p.dim}",
        "change": p.blue,
        "error": p.red,
        "warning": p.gold,
        "rule": p.rule,
        "dim": p.dim,
        "heading": "bold",
        "title": f"bold {p.gold}",
        "roll_good": p.green,
        "roll_mixed": p.gold,
        "roll_bad": p.red,
        "hp_ok": p.green,
        "hp_low": p.gold,
        "hp_bad": f"bold {p.red}",
        "mp": p.blue,
        "gold": p.gold,
        "suggestion": p.blue,
        "good": p.green,
        # framed screens: one colour per section (plan 12)
        "frame_fight": p.red,
        "frame_party": p.green,
        "frame_foes": p.red,
        "frame_move": p.gold,
        "frame_shop": p.gold,
        "frame_wares": p.cyan,
        "frame_bag": p.purple,
        "frame_card": p.blue,
        "frame_gear": p.cyan,
        "frame_worn": p.green,
        "frame_level": p.purple,
        "frame_attrs": p.gold,
        "frame_skills": p.cyan,
        "frame_camp": p.orange,
        "frame_loot": p.green,
        "frame_panel": p.gold,
        "status_effect": p.purple,
        "weakness": p.orange,
        "chosen": f"bold {p.gold}",
        "key": "bold",
        "keycap": f"bold {p.band}",
    }


@dataclass(frozen=True)
class Theme:
    palette: Palette
    color: bool = True

    def style(self, name: str) -> str:
        """A Rich style string; "" when colours are off (or the name has none)."""
        if not self.color:
            return ""
        return _styles(self.palette).get(name, "")

    def hp_style(self, value: int, maximum: int) -> str:
        """Green above half, gold above a quarter, red below."""
        name = "hp_ok" if value * 2 > maximum else "hp_low" if value * 4 > maximum else "hp_bad"
        return self.style(name)

    def speaker(self, index: int) -> str:
        if not self.color:
            return ""
        speakers = self.palette.speakers
        return f"bold {speakers[index % len(speakers)]}"


def choose_theme(name: str | None, no_color: bool, environ: Mapping[str, str]) -> Theme:
    """The theme from the flags; `NO_COLOR` set to anything non-empty turns colours off."""
    palette = PALETTES.get(name or "dark", DARK)
    return Theme(palette, color=not (no_color or environ.get("NO_COLOR")))
