"""Resolve a pack with its ancestors into one validated registry.

Ancestors merge depth-first, parents first, each once. Each pack's `remove` drops
entries inherited so far; then its own entries add to or replace (same kind and id).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from ..content import ContentEntry
from ..economy.prices import DEFAULT_CURRENCY
from ..economy.rewards import DEFAULT_REWARDS, RewardTables
from ..registry import Registry
from ..validation import registry_problems
from .art import DEFAULT_ART, ArtStyle
from .files import PackFiles
from .parse import PackError, ParsedPack, parse_pack_partial


@dataclass(frozen=True)
class PackRef:
    id: str
    version: int


@dataclass
class ResolvedPack:
    registry: Registry
    chain: list[PackRef]  # every pack merged, once each, in merge order
    origins: dict[tuple[str, str], str] = field(default_factory=dict)  # (kind, id) -> "pack/file"
    setting: str = ""  # the chain's setting guides, parents first
    currency: str = DEFAULT_CURRENCY
    rewards: RewardTables = DEFAULT_REWARDS
    art: ArtStyle = DEFAULT_ART


def _chain(pack_id: str, available: Mapping[str, ParsedPack]) -> list[ParsedPack]:
    if pack_id not in available:
        raise PackError([f"unknown pack {pack_id!r}"])
    order: list[ParsedPack] = []
    done: set[str] = set()

    def visit(current: str, path: tuple[str, ...]) -> None:
        if current in path:
            cycle = (*path[path.index(current) :], current)
            raise PackError([f"extends cycle: {' -> '.join(cycle)}"])
        if current in done:
            return
        pack = available[current]
        for parent in pack.manifest.extends:
            if parent not in available:
                raise PackError([f"pack {current!r} extends unknown pack {parent!r}"])
            visit(parent, (*path, current))
        done.add(current)
        order.append(pack)

    visit(pack_id, ())
    return order


def resolve_pack(
    pack_id: str, available: Mapping[str, ParsedPack], *, validate: bool = True
) -> ResolvedPack:
    """The pack merged with its ancestors and (unless `validate=False`, for content checked
    when it was published) validated; raises PackError listing every problem."""
    chain = _chain(pack_id, available)
    merged: dict[tuple[str, str], tuple[ContentEntry, str]] = {}
    errors: list[str] = []
    for pack in chain:
        m = pack.manifest
        for kind, ids in m.remove.items():
            for id in ids:
                if merged.pop((kind, id), None) is None:
                    errors.append(f"{m.id}: cannot remove {kind} {id!r}: not inherited")
        for entry, file in pack.entries:
            merged[(entry.kind, entry.id)] = (entry, f"{m.id}/{file}")
    registry = Registry()
    origins: dict[tuple[str, str], str] = {}
    for key, (entry, origin) in merged.items():
        registry.add(entry)
        origins[key] = origin
    if validate:
        errors += registry_problems(registry, origin=lambda kind, id: f"{origins[(kind, id)]}: ")
    if errors:
        raise PackError(errors)
    currency = next(
        (p.manifest.currency for p in reversed(chain) if p.manifest.currency), DEFAULT_CURRENCY
    )
    rewards = next((p.manifest.rewards for p in reversed(chain) if p.manifest.rewards), None)
    art = next((p.manifest.art for p in reversed(chain) if p.manifest.art), DEFAULT_ART)
    return ResolvedPack(
        registry=registry,
        chain=[PackRef(p.manifest.id, p.manifest.version) for p in chain],
        origins=origins,
        setting="\n\n".join(p.setting for p in chain if p.setting),
        currency=currency,
        rewards=rewards or DEFAULT_REWARDS,
        art=art,
    )


def load_pack(
    pack_id: str, files_by_id: Mapping[str, PackFiles], *, validate: bool = True
) -> ResolvedPack:
    """Parse every pack and resolve `pack_id` in one pass, reporting parse and resolve
    problems together (an upload's validation report), each prefixed `{pack}/`."""
    errors: list[str] = []
    parsed: dict[str, ParsedPack] = {}
    for id, files in files_by_id.items():
        pack, problems = parse_pack_partial(files)
        errors += [f"{id}/{problem}" for problem in problems]
        if pack is not None:
            parsed[id] = pack
    try:
        resolved = resolve_pack(pack_id, parsed, validate=validate)
    except PackError as e:
        errors += [x for x in e.errors if x not in errors]
        raise PackError(errors) from None
    if errors:
        raise PackError(errors)
    return resolved
