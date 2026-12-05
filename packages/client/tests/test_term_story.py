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
        assert line.plain == "◇ Persuade 14 vs 12"
        assert THEME.style(name) in styles(line)
    assert THEME.style("roll_good") != THEME.style("roll_bad")


def test_dialogue_uses_a_stable_speaker_colour() -> None:
    line = render_block(block("dialogue", '"Fools."', speaker="Haske"), THEME)
    assert line.plain == '❝ Haske  "Fools."'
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
    assert render_block(block("roll", "Hit"), plain).plain.startswith("◇")
    assert render_block(block("change", "+5"), plain).plain.startswith("✚")
    assert render_block(block("dialogue", "Hi", speaker="Odo"), plain).plain.startswith("❝")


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
    assert drawn[0].startswith("╶─ turn 3 ") and len(drawn[0]) == 40
    assert drawn[1:4] == ["a", "b", "c"]
    assert drawn[4].startswith("╶─ turn 4 ") and drawn[5] == "d"


def test_turn_rule_and_suggestions() -> None:
    assert turn_rule(12, 30, THEME).plain == "╶─ turn 12 " + "─" * 18 + "╴"
    shown = suggestions_line(["Go", "Stay"], THEME)
    assert shown.plain == " 1  Go\n 2  Stay"  # one per line, the number as a keycap
    assert any(THEME.style("keycap") in str(s.style) for s in shown.spans)


def test_card_pads_labels_and_bolds_headings() -> None:
    panel = Panel(
        panel="look", title="Wendt", rows=[("People", ""), ("Haske", "ferryman"), ("Odo", "a boy")]
    )
    console = Console(file=StringIO(), width=40, color_system=None)
    console.print(card(panel, THEME, 40))
    out = console.file.getvalue()  # type: ignore[attr-defined]
    assert out.splitlines()[0].startswith("╭─ Wendt") and out.splitlines()[-1].startswith("╰")
    assert "Haske  ferryman" in out and "Odo    a boy" in out and "People" in out
    assert all(len(line) <= 40 for line in out.splitlines())


def test_choose_theme_honours_no_color_env() -> None:
    assert choose_theme(None, False, {}).color and choose_theme(None, False, {}).palette == DARK
    assert choose_theme("light", False, {}).palette == LIGHT
    assert not choose_theme(None, False, {"NO_COLOR": "1"}).color
    assert choose_theme(None, False, {"NO_COLOR": ""}).color
    assert not choose_theme("dark", True, {}).color


# --- the framed look (plan 12) ---------------------------------------------------------------


def test_story_markers() -> None:
    gain = render_block(block("change", "+1 lead: The silver"), THEME)
    assert gain.plain == "✚ +1 lead: The silver" and THEME.style("change") in styles(gain)
    minus = chr(0x2212)  # the minus sign the server writes losses with
    loss = render_block(block("change", f"{minus}2 gold"), THEME)
    assert loss.plain == f"{minus}2 gold" and THEME.style("error") in styles(loss)
    assert render_block(block("change", "-3 HP"), THEME).plain == "-3 HP"


def test_cards_are_framed_with_coloured_values() -> None:
    panel = Panel(
        panel="party",
        title="Party",
        rows=[("Mira L2", "HP 30/44 · MP 5/11"), ("Purse", "50 gold"), ("Members", "")],
    )
    shown = card(panel, THEME, 40, currency="gold")
    lines = shown.renderables  # type: ignore[attr-defined]
    assert lines[0].plain.startswith("╭─ Party")
    mira = next(line for line in lines if "Mira" in line.plain)

    def style_of(line: Text, part: str) -> str:
        at = line.plain.index(part)
        return " ".join(str(s.style) for s in line.spans if s.start <= at < s.end)

    assert THEME.style("hp_ok") in style_of(mira, "HP 30/44")
    assert THEME.style("mp") in style_of(mira, "MP 5/11")
    purse = next(line for line in lines if "Purse" in line.plain)
    assert THEME.style("gold") in style_of(purse, "50 gold")


def test_long_card_values_wrap_inside_the_box() -> None:
    long = "The ferryman says the wagons went north before the flood, " * 4
    panel = Panel(panel="notes", title="Notes", rows=[("1", long.strip())])
    lines = [line.plain for line in card(panel, THEME, 60).renderables]  # type: ignore[attr-defined]
    assert all(len(line) <= 60 for line in lines) and len(lines) > 4
    inside = " ".join(line.strip("│ ").strip() for line in lines[1:-1])
    assert " ".join(long.split()) in " ".join(inside.split()).replace("1  ", "", 1)
