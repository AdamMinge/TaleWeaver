"""Two (or more) side-by-side lists with a cursor each, one of them in focus: the shop's
wares and bag, the gear's worn slots and bag. After a new view the cursor stays on the
same item (by key) when it is still there, else it is kept in range."""

from collections.abc import Callable, Sequence


class Columns[K, L]:
    def __init__(
        self, order: tuple[K, ...], lines_of: Callable[[K], Sequence[L]], key_of: Callable[[L], str]
    ) -> None:
        self.order = order
        self.focus: K = order[0]
        self.cursor: dict[K, int] = dict.fromkeys(order, 0)
        self._lines_of, self._key_of = lines_of, key_of

    def lines(self, column: K | None = None) -> Sequence[L]:
        return self._lines_of(self.focus if column is None else column)

    def at(self, column: K) -> L | None:
        lines, i = self._lines_of(column), self.cursor[column]
        return lines[i] if 0 <= i < len(lines) else None

    def current(self) -> L | None:
        return self.at(self.focus)

    def move(self, step: int) -> None:
        lines = self.lines()
        if lines:
            self.cursor[self.focus] = (self.cursor[self.focus] + step) % len(lines)

    def switch(self) -> None:
        self.focus = self.order[(self.order.index(self.focus) + 1) % len(self.order)]

    def remember(self) -> dict[K, str | None]:
        """Each column's item under the cursor, by key: call before taking a new view."""
        held = {}
        for column in self.order:
            line = self.at(column)
            held[column] = self._key_of(line) if line is not None else None
        return held

    def keep(self, held: dict[K, str | None]) -> None:
        """After a new view: back onto the remembered items, else clamped."""
        for column in self.order:
            keys = [self._key_of(line) for line in self._lines_of(column)]
            if held.get(column) in keys:
                self.cursor[column] = keys.index(held[column])  # type: ignore[arg-type]
            else:
                self.cursor[column] = min(self.cursor[column], max(len(keys) - 1, 0))
