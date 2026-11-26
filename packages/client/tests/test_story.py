import pytest
from taleweaver_client.ui.story import render_block, speaker_style
from taleweaver_protocol import StoryBlock


@pytest.mark.parametrize(
    ("kind", "text", "shown"),
    [
        ("player", "look around", "▸ look around"),
        ("roll", "Persuade 14 vs 12 — success", "🎲 Persuade 14 vs 12 — success"),
        ("change", "Lead: the marsh road", "◆ Lead: the marsh road"),
        ("narration", "Rain on the river.", "Rain on the river."),
        ("system", "Saved.", "Saved."),
    ],
)
def test_prefixes(kind: str, text: str, shown: str) -> None:
    assert render_block(StoryBlock(seq=1, kind=kind, text=text)).plain == shown  # type: ignore[arg-type]


def test_styles() -> None:
    assert "bold" in str(render_block(StoryBlock(seq=1, kind="player", text="x")).style)
    system = str(render_block(StoryBlock(seq=1, kind="system", text="x")).style)
    assert "dim" in system and "italic" in system


def test_dialogue_names_the_speaker_in_a_stable_colour() -> None:
    line = render_block(StoryBlock(seq=1, kind="dialogue", text="Fools.", speaker="Old Haske"))
    assert line.plain == "Old Haske: Fools."
    assert speaker_style("Old Haske") == speaker_style("Old Haske")
    assert len({speaker_style(n) for n in ("Ana", "Bo", "Cy", "Di", "Ed", "Flo", "Gus")}) > 1
