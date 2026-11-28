"""The inline client's look: the theme and how each story block is drawn."""

from io import StringIO

from rich.console import Console
from rich.text import Text
from taleweaver_client.term.story import (
    StoryPrinter,
    card,
    render_block,
    speaker_style,
    suggestions_line,
    turn_rule,
)
from taleweaver_client.term.theme import DARK, LIGHT, Theme, choose_theme
from taleweaver_protocol import Panel, StoryBlock

THEME = Theme(DARK, color=True)


def block(kind: str, text: str, **kw: object) -> StoryBlock:
    return StoryBlock.model_validate({"seq": 1, "kind": kind, "text": text} | kw)


def styles(text: Text) -> str:
    return " ".join([str(text.style), *(str(s.style) for s in text.spans)])


def test_player_line_is_banded() -> None:
    line = render_block(block("player", "I ask Haske"), THEME)
    assert line.plain.startswith("▸ You  I ask Haske")
    assert THEME.style("band") in styles(line)


def test_rolls_are_coloured_by_tone() -> None:
    for tone, name in (("good", "roll_good"), ("mixed", "roll_mixed"), ("bad", "roll_bad")):
        line = render_block(block("roll", "Persuade 14 vs 12", tone=tone), THEME)
        assert line.plain == "🎲 Persuade 14 vs 12"
        assert THEME.style(name) in styles(line)
    assert THEME.style("roll_good") != THEME.style("roll_bad")


def test_dialogue_uses_a_stable_speaker_colour() -> None:
    line = render_block(block("dialogue", '"Fools."', speaker="Haske"), THEME)
    assert line.plain == 'Haske: "Fools."'
    assert speaker_style("Haske", THEME) == speaker_style("Haske", THEME)
    assert speaker_style("Haske", THEME) in styles(line)
    assert speaker_style("Haske", THEME) != speaker_style("Odo", THEME)


def test_narration_is_warm_in_dark_and_plain_in_light() -> None:
    dark = render_block(block("narration", "Rain."), THEME)
    assert DARK.narration in styles(dark)
    light = render_block(block("narration", "Rain."), Theme(LIGHT, color=True))
    assert styles(light).strip() == ""


def test_no_color_keeps_markers_but_no_styles() -> None:
    plain = Theme(DARK, color=False)
    for b in (block("player", "Go"), block("roll", "Hit", tone="good"), block("change", "+5")):
        line = render_block(b, plain)
        assert styles(line).strip() == ""
    assert render_block(block("player", "Go"), plain).plain.startswith("▸ You")
    assert render_block(block("roll", "Hit"), plain).plain.startswith("🎲")


def test_printer_draws_a_rule_when_the_turn_changes() -> None:
    printer = StoryPrinter(THEME, lambda: 40)
    drawn: list[str] = []
    for b in (
        block("narration", "a", turn=3),
        block("narration", "b", turn=3),
        block("system", "c"),
        block("narration", "d", turn=4),
    ):
        drawn += [r.plain for r in printer.feed(b)]  # type: ignore[attr-defined]
    assert drawn[0].startswith("── Turn 3 ") and len(drawn[0]) == 40
    assert drawn[1:4] == ["a", "b", "c"]
    assert drawn[4].startswith("── Turn 4 ") and drawn[5] == "d"


def test_turn_rule_and_suggestions() -> None:
    assert turn_rule(12, 30, THEME).plain == "── Turn 12 " + "─" * 19
    assert suggestions_line(["Go", "Stay"], THEME).plain == "  1) Go   2) Stay"


def test_card_pads_labels_and_bolds_headings() -> None:
    panel = Panel(
        panel="look", title="Wendt", rows=[("People", ""), ("Haske", "ferryman"), ("Odo", "a boy")]
    )
    console = Console(file=StringIO(), width=40, color_system=None)
    console.print(card(panel, THEME, 40))
    out = console.file.getvalue()  # type: ignore[attr-defined]
    assert "Wendt" in out.splitlines()[0] and "─" in out.splitlines()[0]
    assert "Haske  ferryman" in out and "Odo    a boy" in out and "People" in out


def test_choose_theme_honours_no_color_env() -> None:
    assert choose_theme(None, False, {}).color and choose_theme(None, False, {}).palette == DARK
    assert choose_theme("light", False, {}).palette == LIGHT
    assert not choose_theme(None, False, {"NO_COLOR": "1"}).color
    assert choose_theme(None, False, {"NO_COLOR": ""}).color
    assert not choose_theme("dark", True, {}).color
