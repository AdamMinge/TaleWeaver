from taleweaver_server.application.brain.narration import LiveFilter, parse_narration
from taleweaver_server.domain.models import NewBlock


def test_parse_paragraphs_dialogue_and_suggestions() -> None:
    blocks, suggestions = parse_narration(
        "Rain falls.\n\n@Old Haske: Fools.\nThe ferry creaks.\n[[suggestions]]\n"
        "- Take the marsh road\n2) Ask about debts\n- a\n- b"
    )
    assert blocks == [
        NewBlock(kind="narration", text="Rain falls."),
        NewBlock(kind="dialogue", text="Fools.", speaker="Old Haske"),
        NewBlock(kind="narration", text="The ferry creaks."),
    ]
    assert suggestions == ["Take the marsh road", "Ask about debts", "a"]


def test_parse_without_mark_and_malformed_dialogue() -> None:
    blocks, suggestions = parse_narration("@ nobody\nplain")
    assert [b.kind for b in blocks] == ["narration"] and suggestions == []
    assert parse_narration("Done.\n[[suggestions]]\n")[1] == []
    long = parse_narration("x\n[[suggestions]]\n- " + "y" * 200)[1]
    assert long == ["y" * 80]


def test_live_filter_hides_the_suggestions_across_chunk_boundaries() -> None:
    live = LiveFilter()
    shown = [live.feed(c) for c in ["Rain. [[sugg", "estions]]\n- x"]]
    assert "".join(shown) + live.flush() == "Rain. "
    assert LiveFilter().feed("@Haske: hi") == "Haske: hi"
    held = LiveFilter()
    assert held.feed("a [[") == "a "
    assert held.flush() == "[["
    split = LiveFilter()
    assert split.feed("one\n") + split.feed("@Haske: hi") == "one\nHaske: hi"
