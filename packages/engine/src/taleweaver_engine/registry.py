"""An index of content entries by kind and id."""

from .content import CONTENT_KINDS, ContentEntry

GUARD_STATUS = "guard"  # what defending applies
BROKEN_STATUS = "broken"  # what a weakness hit applies
REQUIRED_STATUS_IDS = frozenset({GUARD_STATUS, BROKEN_STATUS})

_KIND_OF: dict[type, str] = {cls: kind for kind, cls in CONTENT_KINDS.items()}


class UnknownContentError(KeyError):
    def __init__(self, kind: str, id: str) -> None:
        super().__init__(f"unknown {kind}: {id!r}")
        self.kind = kind
        self.id = id

    def __str__(self) -> str:
        return str(self.args[0])


def _kind_name(cls: type) -> str:
    try:
        return _KIND_OF[cls]
    except KeyError:
        raise TypeError(f"not a content model: {cls!r}") from None


class Registry:
    def __init__(self) -> None:
        self._entries: dict[str, dict[str, ContentEntry]] = {k: {} for k in CONTENT_KINDS}

    def __len__(self) -> int:
        return sum(len(bucket) for bucket in self._entries.values())

    def copy(self) -> "Registry":
        """A new index over the same (frozen) entries."""
        other = Registry()
        other._entries = {k: dict(v) for k, v in self._entries.items()}
        return other

    def add(self, entry: ContentEntry) -> None:
        bucket = self._entries[entry.kind]
        if entry.id in bucket:
            raise ValueError(f"duplicate {entry.kind} id: {entry.id!r}")
        bucket[entry.id] = entry

    def put(self, entry: ContentEntry) -> None:
        """Add the entry, replacing one of the same kind and id (GM-made content)."""
        self._entries[entry.kind][entry.id] = entry

    def get[T: ContentEntry](self, kind: type[T], id: str) -> T:
        entry = self.find(kind, id)
        if entry is None:
            raise UnknownContentError(_kind_name(kind), id)
        return entry

    def find[T: ContentEntry](self, kind: type[T], id: str) -> T | None:
        entry = self._entries[_kind_name(kind)].get(id)
        return entry if isinstance(entry, kind) else None

    def all_of[T: ContentEntry](self, kind: type[T]) -> list[T]:
        return [e for e in self._entries[_kind_name(kind)].values() if isinstance(e, kind)]

    def has(self, kind: str, id: str) -> bool:
        return id in self._entries.get(kind, {})

    def entries(self) -> list[ContentEntry]:
        """Every entry, kind by kind in CONTENT_KINDS order, each in insertion order."""
        return [e for bucket in self._entries.values() for e in bucket.values()]
