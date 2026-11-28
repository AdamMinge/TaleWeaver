"""What can be played: content packs and their classes (archetypes)."""

from ._base import WireModel


class PackInfo(WireModel):
    pack_id: str
    name: str
    description: str
    builtin: bool
    revision: int
    default: bool = False  # the pack the server suggests first (since 1.7)


class ArchetypeInfo(WireModel):
    id: str
    name: str
    attributes: dict[str, int]
    skills: dict[str, int]
    abilities: list[str]
