"""The story as it reaches the terminal: stored blocks printed once and in seq order (a
reconnect replays from the last one shown); while a game opens, its backlog is held and
then cut to the last few turns, with a note of how many were left out."""

from collections.abc import Callable

from rich.console import RenderableType
from taleweaver_protocol import StoryBlock

from .story import StoryPrinter

RECENT_TURNS = 3  # a reopened game shows its last few turns, not its whole story


def recent(blocks: list[StoryBlock], turns: int = RECENT_TURNS) -> tuple[list[StoryBlock], int]:
    """The blocks of the last `turns` turns, and how many earlier turns were cut (blocks
    from a server that doesn't number turns are all kept)."""
    numbered = sorted({b.turn for b in blocks if b.turn is not None})
    if len(numbered) <= turns:
        return blocks, 0
    keep = set(numbered[-turns:])
    return [b for b in blocks if b.turn is None or b.turn in keep], len(numbered) - turns


class StoryFeed:
    def __init__(
        self,
        printer: StoryPrinter,
        say: Callable[[RenderableType], None],
        note: Callable[[str], None],
        before_print: Callable[[], None] = lambda: None,
    ) -> None:
        self._printer, self._say, self._note, self._before = printer, say, note, before_print
        self.last_seq = 0
        self._backlog: dict[int, StoryBlock] | None = None  # seq -> block, while opening

    def begin(self) -> None:
        """A connection opens: a first one holds its backlog; a reconnect holds nothing."""
        self._backlog = {} if self.last_seq == 0 else None

    def take(self, block: StoryBlock) -> None:
        """A stored block: held while opening, else printed unless already shown."""
        if block.seq is None:
            self.print(block)
            return
        if self._backlog is not None:  # opening: a running turn's blocks may come first
            self._backlog.setdefault(block.seq, block)
            self.last_seq = max(self.last_seq, block.seq)
            return
        if block.seq <= self.last_seq:
            return  # already shown (the server replays from our last seq)
        self.last_seq = block.seq
        self.print(block)

    def flush(self) -> None:
        """The backlog ends: its last few turns, in seq order."""
        if self._backlog is None:
            return
        held, self._backlog = self._backlog, None
        shown, cut = recent([held[seq] for seq in sorted(held)])
        if cut:
            self._note(f"… {cut} earlier {'turn' if cut == 1 else 'turns'}")
        for block in shown:
            self.print(block)

    def print(self, block: StoryBlock) -> None:
        self._before()
        for renderable in self._printer.feed(block):
            self._say(renderable)
