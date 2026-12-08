"""Pages of a long list: which page, how big, and how many there are in all."""

from dataclasses import dataclass
from typing import Final

PAGE_SIZE: Final = 25


@dataclass(frozen=True)
class Paging:
    number: int  # from 1
    size: int
    total: int  # items in all

    @property
    def pages(self) -> int:
        return max(1, -(-self.total // self.size))

    @property
    def offset(self) -> int:
        return (self.number - 1) * self.size

    @property
    def first_item(self) -> int:
        """The first item's place on this page, from 1 (0 when there are none)."""
        return self.offset + 1 if self.total else 0

    @property
    def last_item(self) -> int:
        return min(self.offset + self.size, self.total)

    @property
    def has_prev(self) -> bool:
        return self.number > 1

    @property
    def has_next(self) -> bool:
        return self.number < self.pages


def page_of(number: int, total: int, size: int = PAGE_SIZE) -> Paging:
    """Page `number` of `total` items, moved onto the nearest page that exists."""
    pages = max(1, -(-total // size))
    return Paging(number=min(max(1, number), pages), size=size, total=total)
