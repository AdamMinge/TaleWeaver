"""Previewing a pack in the admin panel: an overview of a pack, its entries (searched and
paged, with a short summary of each), and one entry in full: its fields, the entries it
names and the ones that name it, and the picture prompt this version would send.

Every view is of one stored version as a new game would get it (its published ancestors
included); a draft that doesn't resolve today shows its own entries and the reasons.
Resolving a big pack takes about a second, so resolved versions are cached: a stored
version never changes, and the cache key names its ancestors' versions too.
"""

import asyncio
import json
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from taleweaver_engine.content import (
    Ability,
    Archetype,
    ContentEntry,
    Creature,
    Item,
    Skill,
    Source,
    Status,
)
from taleweaver_engine.effects import (
    ALL_NEGATIVE,
    ApplyStatusEffect,
    DamageEffect,
    EffectBase,
    RemoveStatusEffect,
)
from taleweaver_engine.packs import (
    PackError,
    PackFiles,
    load_pack,
    parse_manifest,
    parse_pack_partial,
)
from taleweaver_engine.packs.art import DEFAULT_ART, DEFAULT_FRAMING, ArtStyle, FramingKind
from taleweaver_engine.stats import Attribute

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import PackVersion, User
from taleweaver_server.domain.pictures import PACK_KINDS, PictureKey
from taleweaver_server.domain.ports import UnitOfWork, UnitOfWorkFactory

from .admin import require_admin
from .pack_admin import files_with
from .packs import published_chain
from .paging import Paging, page_of
from .pictures.prompt import build_request
from .pictures.subjects import entry_subject

KIND_ORDER: Final = ("archetype", "creature", "item", "ability", "status", "skill", "source")
ENTRIES_PAGE: Final = 50
CACHED_VERSIONS: Final = 6
SAMPLE_CALLINGS: Final = 12
SEARCH_CAP: Final = 64
_ABBREVIATIONS: Final[Mapping[Attribute, str]] = {
    Attribute.MIGHT: "MIG",
    Attribute.AGILITY: "AGI",
    Attribute.WITS: "WIT",
    Attribute.SPIRIT: "SPI",
    Attribute.PRESENCE: "PRE",
}

Ref = tuple[str, str]  # (kind, id)


def _kind_rank(kind: str) -> int:
    return KIND_ORDER.index(kind) if kind in KIND_ORDER else len(KIND_ORDER)


# --- resolving a version, cached ----------------------------------------------------------


@dataclass(frozen=True)
class Resolved:
    """A version's entries as a new game would get them, and what came with them."""

    entries: list[ContentEntry]  # in KIND_ORDER, then by id
    errors: list[str]  # why it doesn't resolve today ([] when it does)
    by_ref: Mapping[Ref, ContentEntry]
    used_by: Mapping[Ref, list[Ref]]  # the entries that name each entry
    origins: Mapping[Ref, str] = field(default_factory=dict)  # "pack/file.yaml"
    art: ArtStyle = DEFAULT_ART
    setting: str = ""
    currency: str = ""
    chain: tuple[str, ...] = ()  # the packs merged, parents first


def resolved_of(  # noqa: PLR0913 - what a resolved version is made of
    entries: Iterable[ContentEntry],
    errors: list[str],
    *,
    origins: Mapping[Ref, str] | None = None,
    art: ArtStyle = DEFAULT_ART,
    setting: str = "",
    currency: str = "",
    chain: tuple[str, ...] = (),
) -> Resolved:
    ordered = sorted(entries, key=lambda e: (_kind_rank(e.kind), e.id))
    by_ref: dict[Ref, ContentEntry] = {(e.kind, e.id): e for e in ordered}
    used: dict[Ref, list[Ref]] = {}
    for entry in ordered:
        for ref in dict.fromkeys(ref for _, ref in references(entry)):
            if ref in by_ref:
                used.setdefault(ref, []).append((entry.kind, entry.id))
    return Resolved(
        ordered, errors, by_ref, used, dict(origins or {}), art, setting, currency, chain
    )


def _resolve(pack_id: str, files: Mapping[str, PackFiles], own: PackFiles) -> Resolved:
    """Blocking: the merged pack, or the version's own entries and the reasons."""
    try:
        pack = load_pack(pack_id, files)
    except PackError as e:
        parsed, _ = parse_pack_partial(own)
        if parsed is None:
            return resolved_of([], list(e.errors), setting=own.setting)
        art = parsed.manifest.art or DEFAULT_ART
        entries = [entry for entry, _ in parsed.entries]
        return resolved_of(entries, list(e.errors), art=art, setting=own.setting)
    return resolved_of(
        pack.registry.entries(),
        [],
        origins=pack.origins,
        art=pack.art,
        setting=pack.setting,
        currency=pack.currency,
        chain=tuple(p.id for p in pack.chain),
    )


class ResolvedVersions:
    """Resolved versions, the most recently used kept."""

    def __init__(self, size: int = CACHED_VERSIONS) -> None:
        self._size = size
        self._kept: OrderedDict[tuple[str, ...], Resolved] = OrderedDict()

    async def get(self, uow: UnitOfWork, version: PackVersion) -> Resolved:
        manifest = parse_manifest(version.files.manifest)
        ancestors = await published_chain(uow, manifest.extends)
        key = (str(version.id), *sorted(str(v.id) for v in ancestors.values()))
        if key in self._kept:
            self._kept.move_to_end(key)
            return self._kept[key]
        own = version.files.to_pack_files()
        resolved = await asyncio.to_thread(_resolve, manifest.id, files_with(own, ancestors), own)
        self._kept[key] = resolved
        while len(self._kept) > self._size:
            self._kept.popitem(last=False)
        return resolved


async def _version(uow: UnitOfWork, version_id: UUID) -> PackVersion:
    version = await uow.packs.get_version(version_id)
    if version is None:
        raise NotFoundError("pack version", version_id)
    return version


# --- what an entry names, and a line about it -------------------------------------------


def _effect_refs(label: str, effects: Iterable[EffectBase]) -> Iterator[tuple[str, Ref]]:
    for effect in effects:
        if isinstance(effect, DamageEffect):
            yield label, ("source", effect.source)
        elif (
            isinstance(effect, ApplyStatusEffect | RemoveStatusEffect)
            and effect.status != ALL_NEGATIVE
        ):
            yield label, ("status", effect.status)


def _entry_refs(entry: ContentEntry) -> Iterator[tuple[str, Ref]]:
    if isinstance(entry, Creature):
        if entry.attack:
            yield "Attack", ("source", entry.attack.source)
        yield from (("Abilities", ("ability", a)) for a in entry.abilities)
        yield from (("Loot", ("item", loot.item)) for loot in entry.loot)
    elif isinstance(entry, Item):
        if entry.attack:
            yield "Attack", ("source", entry.attack.source)
        yield from (("Grants", ("ability", a)) for a in entry.grants)
        if entry.use:
            yield from _effect_refs("When used", entry.use.effects)
        yield from _effect_refs("Triggers", (t.effect for t in entry.triggers))
    elif isinstance(entry, Archetype):
        yield from (("Skills", ("skill", s)) for s in entry.skills)
        yield from (("Abilities", ("ability", a)) for a in entry.abilities)
        yield from (("Equipment", ("item", i)) for i in entry.equipment.values())
        yield from (("Inventory", ("item", i)) for i in entry.inventory)
        for level, abilities in sorted(entry.progression.items()):
            yield from ((f"Learnable at level {level}", ("ability", a)) for a in abilities)
    elif isinstance(entry, Ability | Status):
        yield from _effect_refs("Effects", entry.effects)


def references(entry: ContentEntry) -> list[tuple[str, Ref]]:
    """(label, (kind, id)) for every entry this one names, each once per label."""
    seen: set[tuple[str, Ref]] = set()
    found = []
    for pair in _entry_refs(entry):
        if pair not in seen:
            seen.add(pair)
            found.append(pair)
    return found


def _words(value: str) -> str:
    return value.replace("_", " ")


def _attributes(values: object) -> str:
    return " · ".join(f"{_ABBREVIATIONS[a]} {getattr(values, a.value)}" for a in Attribute)


def _cost(ability: Ability) -> str:
    c = ability.cost
    parts = [f"{c.mp} MP" if c.mp else "", f"{c.hp} HP" if c.hp else ""]
    parts.append(f"delay {c.delay}")
    parts.append(f"cooldown {c.cooldown}" if c.cooldown else "")
    return ", ".join(p for p in parts if p)


def summary(entry: ContentEntry, currency: str = "") -> list[str]:  # noqa: PLR0911 - one branch a kind
    """A few short facts about an entry, for a list."""
    coin = f" {currency}" if currency else ""
    if isinstance(entry, Creature):
        attack = f"{entry.attack.source} {entry.attack.power}" if entry.attack else ""
        facts = [
            f"level {entry.level}",
            _words(entry.ai.value),
            attack,
            _attributes(entry.attributes),
        ]
        return [f for f in facts if f]
    if isinstance(entry, Item):
        facts = [f"level {entry.level}", _words(entry.slot.value)]
        if entry.value is not None:
            facts.append(f"{entry.value}{coin}")
        if entry.attack:
            facts.append(f"{entry.attack.source} {entry.attack.power}")
        return facts
    if isinstance(entry, Archetype):
        return [_attributes(entry.attributes), f"{len(entry.abilities)} abilities"]
    if isinstance(entry, Ability):
        return [f"level {entry.level}", _words(entry.target.value), _cost(entry)]
    if isinstance(entry, Status):
        turns = f"{entry.duration} turn{'s' if entry.duration != 1 else ''}"
        return ["harmful" if entry.negative else "helpful", turns, _words(entry.stacking)]
    if isinstance(entry, Skill):
        return [entry.attribute.value]
    if isinstance(entry, Source):
        return [entry.category.value]
    return []


def description(entry: ContentEntry) -> str:
    text = getattr(entry, "description", "")
    return text if isinstance(text, str) else ""


def picture_key(pack_id: str, entry: ContentEntry) -> str:
    """The pack picture key an entry is shown with ("" for kinds without pictures)."""
    if entry.kind not in PACK_KINDS:
        return ""
    try:
        return PictureKey.of("pack", pack_id, entry.kind, entry.id).text
    except ValueError:
        return ""  # an id no picture key can carry


# --- the overview -----------------------------------------------------------------------


@dataclass(frozen=True)
class Framing:
    kind: FramingKind
    text: str
    default: bool  # the pack leaves it to DEFAULT_FRAMING


@dataclass(frozen=True)
class Card:
    """An entry in a list: what it is, a few facts, and its picture key."""

    kind: str
    id: str
    name: str
    facts: list[str]
    description: str
    origin: str
    picture: str  # its pack picture key, "" for kinds without pictures


def _card(pack_id: str, resolved: Resolved, entry: ContentEntry) -> Card:
    return Card(
        kind=entry.kind,
        id=entry.id,
        name=entry.name or entry.id,
        facts=summary(entry, resolved.currency),
        description=description(entry),
        origin=resolved.origins.get((entry.kind, entry.id), ""),
        picture=picture_key(pack_id, entry),
    )


@dataclass(frozen=True)
class PackOverview:
    version: PackVersion  # the one described: the latest published, else the newest draft
    description: str
    extends: list[str]
    chain: tuple[str, ...]
    currency: str
    counts: dict[str, int]  # by kind, in KIND_ORDER
    art: ArtStyle
    art_set: bool  # the chain sets a style (else the default one is used)
    framings: list[Framing]
    setting: str
    callings: list[Card]  # the first SAMPLE_CALLINGS, as a taste of the pack
    errors: list[str]


class ShowPackOverview:
    def __init__(self, uow_factory: UnitOfWorkFactory, cache: ResolvedVersions) -> None:
        self._uow_factory, self._cache = uow_factory, cache

    async def execute(self, admin: User, versions: list[PackVersion]) -> PackOverview:
        """The overview of one pack, given its versions (newest first)."""
        require_admin(admin)
        if not versions:
            raise NotFoundError("pack", "")
        version = next((v for v in versions if v.published), versions[0])
        async with self._uow_factory() as uow:
            resolved = await self._cache.get(uow, version)
        manifest = parse_manifest(version.files.manifest)
        counts: dict[str, int] = {}
        for entry in resolved.entries:
            counts[entry.kind] = counts.get(entry.kind, 0) + 1
        art = resolved.art
        framings = [
            Framing(kind, art.framing_for(kind), kind not in art.framing)
            for kind in DEFAULT_FRAMING
        ]
        callings = [
            _card(version.pack_id, resolved, e) for e in resolved.entries if e.kind == "archetype"
        ][:SAMPLE_CALLINGS]
        return PackOverview(
            version=version,
            description=manifest.description,
            extends=list(manifest.extends),
            chain=resolved.chain,
            currency=resolved.currency,
            counts=counts,
            art=art,
            art_set=art != DEFAULT_ART,
            framings=framings,
            setting=resolved.setting,
            callings=callings,
            errors=resolved.errors,
        )


# --- browsing entries -------------------------------------------------------------------


@dataclass(frozen=True)
class EntriesPage:
    version: PackVersion
    kinds: dict[str, int]  # every kind's count, in KIND_ORDER
    kind: str  # "": every kind
    text: str  # what the search asked for
    entries: list[Card]  # this page of the ones kept
    paging: Paging
    errors: list[str]  # why it doesn't resolve today (its own entries are shown instead)


def _matches(entry: ContentEntry, wanted: str) -> bool:
    return any(wanted in t.casefold() for t in (entry.id, entry.name, description(entry)))


class BrowseEntries:
    """One version's entries, as a new game would get them (drafts too): by kind, by
    words in their id, name or description, a page at a time."""

    def __init__(self, uow_factory: UnitOfWorkFactory, cache: ResolvedVersions) -> None:
        self._uow_factory, self._cache = uow_factory, cache

    async def execute(  # noqa: PLR0913 - the version, its filters and the page
        self,
        admin: User,
        version_id: UUID,
        *,
        kind: str = "",
        text: str = "",
        page: int = 1,
        size: int = ENTRIES_PAGE,
    ) -> EntriesPage:
        require_admin(admin)
        async with self._uow_factory() as uow:
            version = await _version(uow, version_id)
            resolved = await self._cache.get(uow, version)
        kinds: dict[str, int] = {}
        for entry in resolved.entries:
            kinds[entry.kind] = kinds.get(entry.kind, 0) + 1
        kind = kind if kind in kinds else ""
        wanted = text.strip()[:SEARCH_CAP].casefold()
        kept = [
            e
            for e in resolved.entries
            if kind in ("", e.kind) and (not wanted or _matches(e, wanted))
        ]
        paging = page_of(page, len(kept), size)
        cards = [
            _card(version.pack_id, resolved, e)
            for e in kept[paging.offset : paging.offset + paging.size]
        ]
        return EntriesPage(
            version, kinds, kind, text.strip()[:SEARCH_CAP], cards, paging, resolved.errors
        )


# --- one entry --------------------------------------------------------------------------


@dataclass(frozen=True)
class Link:
    kind: str
    id: str
    name: str
    found: bool  # the version has an entry by that kind and id


@dataclass(frozen=True)
class PicturePlan:
    """What this version would ask the image service for, for this entry."""

    key: str
    framing: FramingKind
    prompt: str
    negative: str
    width: int
    height: int


@dataclass(frozen=True)
class EntryView:
    version: PackVersion
    card: Card
    fields: dict[str, object]  # the entry's own fields, as stored (no id, kind or name)
    refers_to: list[tuple[str, list[Link]]]  # (label, links), in the entry's order
    used_by: list[tuple[str, list[Link]]]  # (kind, links), in KIND_ORDER
    picture: PicturePlan | None
    dump: str  # the whole entry as JSON


def _link(resolved: Resolved, ref: Ref) -> Link:
    found = resolved.by_ref.get(ref)
    return Link(ref[0], ref[1], (found.name or found.id) if found else ref[1], found is not None)


def _grouped(pairs: Iterable[tuple[str, Link]]) -> list[tuple[str, list[Link]]]:
    groups: dict[str, list[Link]] = {}
    for label, link in pairs:
        groups.setdefault(label, []).append(link)
    return list(groups.items())


def _gear_names(resolved: Resolved, entry: ContentEntry) -> list[str]:
    if not isinstance(entry, Archetype):
        return []
    found = (resolved.by_ref.get(("item", i)) for i in entry.equipment.values())
    return [item.name for item in found if item is not None and item.name]


def _picture(pack_id: str, resolved: Resolved, entry: ContentEntry) -> PicturePlan | None:
    key_text = picture_key(pack_id, entry)
    framed = entry_subject(entry, _gear_names(resolved, entry)) if key_text else None
    if framed is None:
        return None
    framing, subject = framed
    request = build_request(resolved.art, framing, PictureKey.parse(key_text), subject, remakes=0)
    return PicturePlan(
        key_text, framing, request.prompt, request.negative, request.width, request.height
    )


class ShowEntry:
    def __init__(self, uow_factory: UnitOfWorkFactory, cache: ResolvedVersions) -> None:
        self._uow_factory, self._cache = uow_factory, cache

    async def execute(self, admin: User, version_id: UUID, kind: str, entry_id: str) -> EntryView:
        """One entry of a version in full; NotFoundError when the version hasn't it."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            version = await _version(uow, version_id)
            resolved = await self._cache.get(uow, version)
        entry = resolved.by_ref.get((kind, entry_id))
        if entry is None:
            raise NotFoundError(kind or "entry", entry_id)
        data = entry.model_dump(mode="json")
        fields = {k: v for k, v in data.items() if k not in ("id", "kind", "name", "description")}
        used_by = sorted(
            resolved.used_by.get((kind, entry_id), []), key=lambda r: (_kind_rank(r[0]), r[1])
        )
        return EntryView(
            version=version,
            card=_card(version.pack_id, resolved, entry),
            fields=fields,
            refers_to=_grouped((label, _link(resolved, ref)) for label, ref in references(entry)),
            used_by=_grouped((ref[0], _link(resolved, ref)) for ref in used_by),
            picture=_picture(version.pack_id, resolved, entry),
            dump=json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False),
        )
