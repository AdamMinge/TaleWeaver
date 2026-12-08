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


def test_a_speaker_is_named_by_whole_name_or_by_words_no_one_else_has() -> None:
    from uuid import uuid4

    from taleweaver_engine.character import CharacterSheet
    from taleweaver_engine.stats import Attributes
    from taleweaver_server.application.brain.narration import name_speakers
    from taleweaver_server.domain.world import Entity, EntityKind

    game = uuid4()

    def person(id: str, name: str, *, secret: bool = False) -> Entity:
        return Entity(
            game_id=game,
            id=id,
            kind=EntityKind.PERSON,
            name=name,
            summary="",
            secret=secret,
            created_turn=0,
            updated_turn=0,
        )

    hero = CharacterSheet(id="hero", name="Ulrich Brandt", attributes=Attributes())
    people = [
        person("haske", "Old Haske"),
        person("ferryman", "the Ferryman"),
        person("varga", "Varga", secret=True),  # a secret's face is never shown
        person("anna-brandt", "Anna Brandt"),
    ]
    said = [
        NewBlock(kind="dialogue", text="Fools.", speaker=name)
        for name in ("Old Haske", "Haske", "ferryman", "Varga", "Brandt", "Ulrich", "Nobody")
    ]
    named = name_speakers([NewBlock(kind="narration", text="Rain."), *said], [hero], people)
    assert [b.speaker_ref for b in named] == [
        None,
        "entity/haske",
        "entity/haske",
        "entity/ferryman",
        None,
        None,  # two Brandts: no guess
        "member/hero",
        None,
    ]


def test_a_story_block_shows_its_speakers_portrait_and_its_roll() -> None:
    from uuid import uuid4

    from builders import T0
    from taleweaver_protocol import RollSide, RollView
    from taleweaver_server.application.views import story_block
    from taleweaver_server.domain.models import StoredBlock

    game = uuid4()
    roll = RollView(sides=[RollSide(name="Mira", natural=12, total=15)], dc=12, outcome="success")

    def block(ref: str | None) -> StoredBlock:
        return StoredBlock(
            game_id=game,
            seq=1,
            turn=1,
            kind="dialogue",
            text="Hm.",
            speaker="Haske",
            created_at=T0,
            speaker_ref=ref,
            roll=roll,
        )

    assert story_block(block("entity/haske")).speaker_picture == (
        f"games/{game}/pictures/entity/haske"
    )
    assert story_block(block("member/hero")).speaker_picture.endswith("/member/hero")
    assert story_block(block(None)).speaker_picture == ""
    assert story_block(block("weird/thing")).speaker_picture == ""
    assert story_block(block("entity/../x")).speaker_picture == ""
    assert story_block(block(None)).roll == roll
