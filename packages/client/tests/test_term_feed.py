"""The story feed: stored blocks printed once, in seq order; a long backlog cut short."""

from typing import Any

from taleweaver_client.term.feed import StoryFeed
from taleweaver_client.term.story import StoryPrinter
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import StoryBlock

THEME = Theme(DARK, color=False)


def block(seq: int, text: str, turn: int | None = None) -> StoryBlock:
    return StoryBlock(seq=seq, kind="narration", text=text, turn=turn)


def feed() -> tuple[StoryFeed, list[str]]:
    printed: list[str] = []

    def say(renderable: Any) -> None:
        printed.append(renderable.plain)

    return StoryFeed(StoryPrinter(THEME, lambda: 40), say, printed.append), printed


def test_feed_prints_new_blocks_once_in_seq_order() -> None:
    story, printed = feed()
    story.begin()  # opening: blocks are held until the backlog ends
    for b in (block(2, "b"), block(1, "a"), block(2, "b again")):
        story.take(b)
    assert printed == []
    story.flush()
    assert printed == ["a", "b"] and story.last_seq == 2
    story.take(block(2, "old"))  # a reconnect replays what was shown
    story.take(block(3, "c"))
    assert printed == ["a", "b", "c"]


def test_feed_cuts_a_long_backlog_to_the_last_turns() -> None:
    story, printed = feed()
    story.begin()
    for n in range(1, 7):
        story.take(block(n, f"turn {n}", turn=n))
    story.flush()
    assert "… 3 earlier turns" in printed
    assert [p for p in printed if p.startswith("turn")] == ["turn 4", "turn 5", "turn 6"]


def test_a_reconnect_after_the_first_blocks_holds_nothing() -> None:
    story, printed = feed()
    story.take(block(1, "a"))  # not opening: printed at once
    story.begin()  # a reconnect with last_seq > 0: no backlog to hold
    story.take(block(2, "b"))
    assert [p for p in printed if not p.startswith("╶")] == ["a", "b"]
