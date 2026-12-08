"""What a picture key shows: its framing, its words and its pack's art style.

The style is always the pack's latest published one (one look for everything). The words
come from the game's own content when there is a game (a pack entry dropped in a later
revision still gets its picture), else from the latest published pack. A secret entity
resolves to nothing: no picture can show what the player doesn't know.
"""

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Archetype, ContentEntry, Creature, Item, Slot
from taleweaver_engine.packs import PackError, ResolvedPack, load_pack
from taleweaver_engine.packs.art import DEFAULT_ART, ArtStyle, FramingKind
from taleweaver_engine.registry import Registry

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import Game
from taleweaver_server.domain.pictures import PictureKey
from taleweaver_server.domain.ports import UnitOfWork
from taleweaver_server.domain.world import EntityKind, names_a_secret

from ..packs import latest_chain
from .prompt import subject_text, unsafe

CACHED_PACKS: Final = 8

_ENTITY_FRAMING: Final[Mapping[EntityKind, FramingKind]] = {
    EntityKind.PERSON: "person",
    EntityKind.PLACE: "place",
    EntityKind.FACTION: "faction",
}
_SLOT_WORDS: Final[Mapping[Slot, str]] = {
    Slot.MAIN_HAND: "a weapon",
    Slot.OFF_HAND: "an off-hand shield or blade",
    Slot.ARMOR: "a piece of armour",
    Slot.ACCESSORY: "a small accessory or trinket",
    Slot.CONSUMABLE: "a potion or remedy in a small container",
    Slot.MISC: "an object",
}
_GEAR_SLOTS: Final = (Slot.MAIN_HAND, Slot.OFF_HAND, Slot.ARMOR)


@dataclass(frozen=True)
class ResolvedSubject:
    framing: FramingKind
    subject: str
    art: ArtStyle
    pack_id: str | None  # set for pack pictures
    game_id: UUID | None  # set for game pictures


def game_pack_id(game: Game) -> str:
    """The game's own pack: the end of its chain."""
    return game.chain[-1].pack_id


def _names(registry: Registry, ids: list[str]) -> list[str]:
    return [item.name for i in ids if (item := registry.find(Item, i)) is not None and item.name]


def entry_subject(entry: ContentEntry, gear_names: list[str]) -> tuple[FramingKind, str] | None:
    """The framing and words for a pack entry (None for kinds without pictures)."""
    if isinstance(entry, Creature):
        return "creature", subject_text(entry.name, [entry.description])
    if isinstance(entry, Item):
        return "item", subject_text(entry.name, [_SLOT_WORDS[entry.slot]])
    if isinstance(entry, Archetype):
        carrying = f"carrying {' and '.join(gear_names)}" if gear_names else ""
        return "archetype", subject_text(entry.name, [carrying])
    return None


def member_subject(sheet: CharacterSheet, archetype: str, gear_names: list[str]) -> str:
    details = [f"a {archetype}" if archetype else ""]
    if gear_names:
        details.append(f"carrying {' and '.join(gear_names)}")
    return subject_text(sheet.name, details)


class PackCache:
    """Latest published packs, parsed once per set of versions (versions never change)."""

    def __init__(self) -> None:
        self._resolved: OrderedDict[tuple[str, ...], ResolvedPack] = OrderedDict()

    async def latest(self, uow: UnitOfWork, pack_id: str) -> ResolvedPack | None:
        try:
            chain = await latest_chain(uow, pack_id)
        except NotFoundError:
            return None
        key = (pack_id, *sorted(str(v.id) for v in chain.values()))
        if key in self._resolved:
            self._resolved.move_to_end(key)
            return self._resolved[key]
        files = {i: v.files.to_pack_files() for i, v in chain.items()}
        try:
            resolved = load_pack(pack_id, files, validate=False)
        except PackError:
            return None
        self._resolved[key] = resolved
        while len(self._resolved) > CACHED_PACKS:
            self._resolved.popitem(last=False)
        return resolved


class PictureSubjects:
    def __init__(self, packs: PackCache | None = None) -> None:
        self.packs = packs or PackCache()

    async def resolve(
        self, uow: UnitOfWork, key: PictureKey, *, game_hint: UUID | None = None
    ) -> ResolvedSubject | None:
        if key.scope == "pack":
            return await self._pack(uow, key, game_hint)
        return await self._game(uow, key)

    async def _pack(
        self, uow: UnitOfWork, key: PictureKey, game_hint: UUID | None
    ) -> ResolvedSubject | None:
        latest = await self.packs.latest(uow, key.owner)
        if latest is None:
            return None
        entry: ContentEntry | None = None
        gear: list[str] = []
        if game_hint is not None and (
            found := await uow.content.entry(game_hint, key.kind, key.subject)
        ):
            entry = found[0]
            if isinstance(entry, Archetype):
                gear = await self._game_item_names(uow, game_hint, list(entry.equipment.values()))
        else:
            entry = latest.registry.find(ENTRY_TYPES[key.kind], key.subject)
            if isinstance(entry, Archetype):
                gear = _names(latest.registry, list(entry.equipment.values()))
        if entry is None:
            return None
        framed = entry_subject(entry, gear)
        if framed is None:
            return None
        return ResolvedSubject(framed[0], framed[1], latest.art, key.owner, None)

    async def _game(self, uow: UnitOfWork, key: PictureKey) -> ResolvedSubject | None:
        game_id = key.game_id
        assert game_id is not None
        game = await uow.games.get(game_id)
        if game is None:
            return None
        latest = await self.packs.latest(uow, game_pack_id(game))
        art = latest.art if latest else DEFAULT_ART
        framed = await self._game_subject(uow, game_id, key)
        if framed is None or unsafe(framed[1]):
            return None  # nothing to draw, or words no picture here shows
        return ResolvedSubject(framed[0], framed[1], art, None, game_id)

    async def _game_subject(
        self, uow: UnitOfWork, game_id: UUID, key: PictureKey
    ) -> tuple[FramingKind, str] | None:
        if key.kind in ("creature", "item"):
            found = await uow.content.entry(game_id, key.kind, key.subject)
            return entry_subject(found[0], []) if found else None
        if key.kind == "entity":
            entity = await uow.entities.get(game_id, key.subject)
            if entity is None or entity.secret or entity.kind not in _ENTITY_FRAMING:
                return None
            summary = entity.summary  # only as the player may read it (as the codex shows)
            if names_a_secret(summary, await uow.entities.list(game_id)):
                summary = ""
            return _ENTITY_FRAMING[entity.kind], subject_text(entity.name, [summary])
        if key.kind == "member":
            sheet = next((m for m in await uow.party.members(game_id) if m.id == key.subject), None)
            if sheet is None:
                return None
            archetype = ""
            if sheet.archetype and (
                found := await uow.content.entry(game_id, "archetype", sheet.archetype)
            ):
                archetype = found[0].name
            worn = [sheet.equipment[s] for s in _GEAR_SLOTS if s in sheet.equipment]
            gear = await self._game_item_names(uow, game_id, worn)
            return "person", member_subject(sheet, archetype, gear)
        return None

    async def _game_item_names(self, uow: UnitOfWork, game_id: UUID, ids: list[str]) -> list[str]:
        names = []
        for item_id in ids:
            found = await uow.content.entry(game_id, "item", item_id)
            if found is not None and found[0].name:
                names.append(found[0].name)
        return names


ENTRY_TYPES: Final[Mapping[str, type[ContentEntry]]] = {
    "creature": Creature,
    "item": Item,
    "archetype": Archetype,
}
