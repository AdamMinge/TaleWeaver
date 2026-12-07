from brain_builders import world_of
from taleweaver_server.application.views import status_line


def test_status_line_from_the_world() -> None:
    line = status_line(world_of())
    assert (line.hero, line.level, line.coins, line.currency) == ("Mira", 1, 50, "crowns")
    assert (line.hp, line.max_hp) == (44, 44) and line.mp == line.max_mp
    assert (line.day, line.hour, line.place) == (1, 8, "Wendt")


def test_a_secret_place_is_not_named() -> None:
    assert status_line(world_of(secret_place=True)).place == ""


def test_story_block_carries_its_turn() -> None:
    from uuid import uuid4

    from builders import T0
    from taleweaver_server.application.views import story_block
    from taleweaver_server.domain.models import StoredBlock

    stored = StoredBlock(
        game_id=uuid4(),
        seq=9,
        turn=4,
        kind="roll",
        text="Persuade 14",
        speaker=None,
        created_at=T0,
        tone="good",
    )
    block = story_block(stored)
    assert (block.seq, block.turn, block.tone) == (9, 4, "good")
