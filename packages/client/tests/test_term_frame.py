"""The framing kit: boxes, compact headers, bars and key hints, all one cell per glyph."""

from prompt_toolkit.utils import get_cwidth
from rich.text import Text
from taleweaver_client.term.frame import GLYPHS, bar, box, compact, keys, ratio, side_by_side
from taleweaver_client.term.theme import DARK, LIGHT, Theme

THEME = Theme(DARK)


def plain(lines: list[Text]) -> list[str]:
    return [line.plain for line in lines]


def test_box_draws_rounded_borders_with_title_and_right_text() -> None:
    drawn = plain(box("PARTY", [Text("Mira")], 20, "green"))
    assert drawn == [
        "╭─ PARTY " + "─" * 10 + "╮",
        "│ Mira" + " " * 13 + "│",
        "╰" + "─" * 18 + "╯",
    ]
    right = plain(box("FIGHT", [Text("x")], 30, "red", right=Text("fair")))
    assert right[0].endswith("─ fair ─╮") and right[0].startswith("╭─ FIGHT ─")
    cut = plain(box("BAG", [Text("x" * 50)], 20, "purple"))
    assert all(get_cwidth(line) == 20 for line in [*drawn, *cut])
    assert all(get_cwidth(line) == 30 for line in right)


def test_compact_header_is_one_line() -> None:
    assert compact("FOES", "red", 30).plain == "━ FOES " + "━" * 23
    with_right = compact("SHOP", "gold", 30, right=Text("h haggle"))
    assert with_right.plain.startswith("━ SHOP ━") and with_right.plain.endswith(" h haggle ━")
    assert get_cwidth(with_right.plain) == 30


def test_side_by_side_pads_the_left_block() -> None:
    left, right = [Text("ab"), Text("c")], [Text("1"), Text("2"), Text("3")]
    assert plain(side_by_side(left, right, 5)) == ["ab     1", "c      2", "       3"]


def test_bar_and_ratio() -> None:
    assert bar(30, 44, 10, "green", "dim").plain == "▰▰▰▰▰▰▰▱▱▱"
    assert bar(0, 0, 4, "green", "dim").plain == "▱▱▱▱"
    assert bar(99, 10, 4, "green", "dim").plain == "▰▰▰▰"  # never past full
    assert ratio("30/44") == (30, 44) and ratio(" 5/11 ") == (5, 11)
    assert ratio("—") is None and ratio("4 → 6") is None


def test_keys_are_bold_and_their_words_dim() -> None:
    hint = keys([("↑↓", "choose"), ("⏎", "act")], THEME)
    assert hint.plain == "↑↓ choose · ⏎ act"
    bold = [hint.plain[s.start : s.end] for s in hint.spans if "bold" in str(s.style)]
    assert bold == ["↑↓", "⏎"]


def test_every_glyph_is_one_cell_wide() -> None:
    for ch in GLYPHS + "╭╮╰╯│─━·" + chr(0x203A):  # and the turn order's single angle
        assert get_cwidth(ch) == 1, ch
    assert "⚔" not in GLYPHS and "⛨" not in GLYPHS


NEW_STYLES = [
    "frame_fight",
    "frame_party",
    "frame_foes",
    "frame_move",
    "frame_shop",
    "frame_wares",
    "frame_bag",
    "frame_card",
    "frame_gear",
    "frame_worn",
    "frame_level",
    "frame_attrs",
    "frame_skills",
    "frame_camp",
    "frame_loot",
    "frame_panel",
    "status_effect",
    "weakness",
    "chosen",
    "key",
    "keycap",
]


def test_every_new_style_exists_in_both_palettes() -> None:
    for palette in (DARK, LIGHT):
        theme = Theme(palette)
        for name in NEW_STYLES:
            assert theme.style(name), (palette, name)
        assert theme.hp_style(30, 44) == theme.style("hp_ok")
        assert theme.hp_style(20, 44) == theme.style("hp_low")
        assert theme.hp_style(5, 44) == theme.style("hp_bad")


def test_no_color_has_no_styles_but_keeps_glyphs() -> None:
    plain_theme = Theme(DARK, color=False)
    assert all(plain_theme.style(name) == "" for name in NEW_STYLES)
    drawn = box("PARTY", [bar(3, 4, 4, plain_theme.style("hp_ok"), "")], 12, "")
    assert drawn[0].plain.startswith("╭─ PARTY") and "▰▰▰▱" in drawn[1].plain
    assert all(not span.style for line in drawn for span in line.spans)
