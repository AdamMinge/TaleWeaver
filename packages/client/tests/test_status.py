from taleweaver_client.ui.status import render_status
from taleweaver_protocol import StatusLine


def status(**over: object) -> StatusLine:
    base = dict(
        hero="Mira",
        level=2,
        hp=40,
        max_hp=44,
        mp=11,
        max_mp=11,
        coins=50,
        currency="gold",
        day=3,
        hour=19,
        place="Wendt",
    )
    return StatusLine.model_validate(base | over)


def styles(text) -> str:  # type: ignore[no-untyped-def]
    return " ".join(str(span.style) for span in text.spans)


def test_status_line_text_and_low_hp() -> None:
    shown = render_status(status(), "Drowned Road", "thinking…")
    assert shown.plain == (
        "Mira L2 · HP 40/44 · MP 11/11 · 50 gold · Day 3, 19:00 · Wendt · thinking…"
    )
    assert "red" not in styles(shown)
    low = render_status(status(hp=10), "Drowned Road")
    assert "red" in styles(low) and low.plain.endswith("Wendt")
    drained = render_status(status(mp=0), "Drowned Road")
    assert "blue" in styles(drained)


def test_an_unknown_place_is_left_out() -> None:
    assert render_status(status(place=""), "T").plain.endswith("Day 3, 19:00")


def test_status_without_a_status_line_shows_the_title() -> None:
    assert render_status(None, "Drowned Road", "Connecting…").plain == "Drowned Road · Connecting…"
    assert render_status(None, "Drowned Road").plain == "Drowned Road"
