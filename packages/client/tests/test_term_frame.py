"""The framing kit: boxes, compact headers, bars and key hints, all one cell per glyph."""

from typing import Any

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


# --- fitting a screen's blocks into its rows -------------------------------------------------


def block(title: str, n: int, **kw: Any) -> Any:
    from taleweaver_client.term.frame import Block

    return Block(title, "green", [Text(f"{title.lower()} {i}") for i in range(n)], **kw)  # type: ignore[arg-type]


def test_fit_frames_when_there_is_room() -> None:
    from taleweaver_client.term.frame import fit

    drawn = plain(fit([block("A", 4), block("B", 4), block("C", 4)], 20, 80, THEME))
    assert len(drawn) == 18 and drawn[0].startswith("╭─ A") and drawn[-1].startswith("╰")
    assert all(len(line) <= 80 for line in drawn)


def test_fit_goes_compact_when_short() -> None:
    from taleweaver_client.term.frame import fit

    full = dict(minimum=4)  # lists that may not shrink: framed needs 18 rows
    drawn = plain(
        fit([block("A", 4, **full), block("B", 4, **full), block("C", 4, **full)], 15, 80, THEME)
    )
    assert len(drawn) == 15 and drawn[0].startswith("━ A") and not any("╭" in d for d in drawn)


def test_fit_shrinks_the_log_first_then_optional_lines_then_lists() -> None:
    from taleweaver_client.term.frame import fit

    log = block("LOG", 5, rank=-1, bare=True)
    party = block("PARTY", 4, optional=frozenset({1, 3}))
    moves = block("MOVES", 4, minimum=3)
    drawn = plain(fit([log, party, moves], 13, 80, THEME))  # a bare log: no border
    assert drawn.count("log 4") == 1 and not any("log 3" in d for d in drawn)  # the newest only
    assert sum("party" in d for d in drawn) == 4  # members kept both lines
    assert len(drawn) == 13
    tighter = plain(fit([log, party, moves], 11, 80, THEME))
    assert sum("party" in d for d in tighter) == 2  # second lines dropped next
    assert next(d for d in tighter if "moves" in d).startswith("│ moves 0")


def test_fit_keeps_the_cursor_in_view() -> None:
    from taleweaver_client.term.frame import fit

    drawn = plain(fit([block("BAG", 10, cursor=8, minimum=3)], 5, 80, THEME))
    assert len(drawn) == 5 and any("bag 8" in d for d in drawn)


def test_pairs_sit_side_by_side_and_stack_below_the_wide_threshold() -> None:
    from taleweaver_client.term.frame import fit

    pair = (block("WARES", 2), block("BAG", 2))
    wide = plain(fit([pair], 20, 80, THEME))
    assert len(wide) == 4 and "╭─ WARES" in wide[0] and "╭─ BAG" in wide[0]
    assert all(len(line) <= 80 for line in wide)
    narrow = plain(fit([pair], 20, 60, THEME))
    assert len(narrow) == 8 and narrow[4].startswith("╭─ BAG")
    assert all(len(line) <= 60 for line in narrow)


def test_free_lines_pass_through_and_are_cut_to_width() -> None:
    from taleweaver_client.term.frame import fit

    drawn = plain(fit([Text("x" * 100), block("A", 1)], 10, 40, THEME))
    assert drawn[0] == "x" * 40 and drawn[1].startswith("╭─ A")


# --- review fixes ----------------------------------------------------------------------------


def test_compact_after_framed_keeps_every_member() -> None:
    from taleweaver_client.term.frame import Block, fit

    party = Block(
        "PARTY",
        "green",
        [Text(t) for t in ("Hero0", "mp0", "Hero1", "mp1", "Hero2", "mp2", "Hero3", "mp3")],
        optional=frozenset({1, 3, 5, 7}),
        minimum=4,
    )
    moves = block("MOVES", 6, minimum=6, cursor=0)  # framed needs 17 rows at least
    drawn = plain(fit([block("HEAD", 1, minimum=1), party, moves], 14, 80, THEME))
    assert drawn[0].startswith("━ HEAD")  # compact
    assert all(f"Hero{i}" in "\n".join(drawn) for i in range(4))  # and nobody hidden
    assert not any(line.strip() == "" for line in drawn)  # no blank rows


def test_when_nothing_fits_the_cursor_and_free_lines_stay() -> None:
    from taleweaver_client.term.frame import Block, fit

    big = Block("SIDES", "red", [Text(f"side {i}") for i in range(10)], minimum=10)
    moves = Block("MOVES", "gold", [Text(f"move {i}") for i in range(6)], cursor=5, minimum=3)
    drawn = plain(fit([big, moves, Text("Saved.")], 8, 80, THEME))
    assert len(drawn) <= 8 and "move 5" in "\n".join(drawn) and drawn[-1] == "Saved."


# --- paired boxes stay coherent --------------------------------------------------------------


def test_a_pair_shrinks_its_taller_side_and_both_boxes_end_together() -> None:
    from taleweaver_client.term.frame import fit

    pair = (block("ATTRS", 5, minimum=2), block("SKILLS", 20, minimum=1))
    drawn = plain(fit([pair], 12, 80, THEME))
    joined = "\n".join(drawn)
    assert all(f"attrs {i}" in joined for i in range(5))  # the short side keeps every row
    assert "skills 9" in joined and "skills 10" not in joined  # the long one fits the rest
    assert len(drawn) == 12 and drawn[-1].count("╰") == 2  # both boxes end on one line


def test_the_longest_list_gives_up_rows_first() -> None:
    from taleweaver_client.term.frame import fit

    bag = block("BAG", 15, minimum=3, cursor=0)
    card = block("CARD", 3, minimum=1)
    drawn = plain(fit([bag, card], 12, 80, THEME))
    assert sum("card" in d for d in drawn) == 3  # the card is read whole
    assert len(drawn) == 12


def test_a_narrow_box_keeps_its_corner() -> None:
    drawn = plain(
        box("CAMP", [Text("x")], 30, "", right=Text("Day 3, 19:00 · The Whispering Woods"))
    )
    assert drawn[0].endswith("╮") and len(drawn[0]) == 30 and drawn[0].startswith("╭─ CAMP")
