"""Content validation shared by pack loading and GM-made content.

`entry_problems` checks one entry against a registry (references, archetype rules, value,
budget); `registry_problems` checks a whole registry (every entry, status cycles,
required statuses).
"""

from collections.abc import Callable, Iterator
from functools import singledispatch

from .budget import StatusCycleError, over_budget
from .content import (
    Ability,
    Archetype,
    ContentEntry,
    Creature,
    Item,
    Status,
)
from .effects import ALL_NEGATIVE, ApplyStatusEffect, EffectBase
from .registry import REQUIRED_STATUS_IDS, Registry, UnknownContentError

STARTING_LEVEL = 1

Origin = Callable[[str, str], str]


def _missing(registry: Registry, kind: str, ref: str, where: str = "") -> list[str]:
    return [] if registry.has(kind, ref) else [f"unknown {kind} {ref!r}{where}"]


def _effect_problems(registry: Registry, effects: list[EffectBase], where: str = "") -> list[str]:
    problems: list[str] = []
    for e in effects:
        source = getattr(e, "source", None)
        if source is not None:
            problems += _missing(registry, "source", source, where)
        status = getattr(e, "status", None)
        if status is not None and status != ALL_NEGATIVE:
            problems += _missing(registry, "status", status, where)
    return problems


@singledispatch
def _reference_problems(entry: ContentEntry, registry: Registry) -> list[str]:
    return []  # sources and skills reference nothing


@_reference_problems.register
def _status_refs(entry: Status, registry: Registry) -> list[str]:
    return _effect_problems(registry, list(entry.effects))


@_reference_problems.register
def _ability_refs(entry: Ability, registry: Registry) -> list[str]:
    return _effect_problems(registry, list(entry.effects))


@_reference_problems.register
def _item_refs(entry: Item, registry: Registry) -> list[str]:
    problems: list[str] = []
    if entry.attack:
        problems += _missing(registry, "source", entry.attack.source, " in attack")
    for t in entry.triggers:
        problems += _effect_problems(registry, [t.effect], f" in {t.event} trigger")
    if entry.use:
        problems += _effect_problems(registry, list(entry.use.effects), " in use")
    for ability_id in entry.grants:
        problems += _missing(registry, "ability", ability_id, " in grants")
    return problems


@_reference_problems.register
def _creature_refs(entry: Creature, registry: Registry) -> list[str]:
    problems: list[str] = []
    for ability_id in entry.abilities:
        problems += _missing(registry, "ability", ability_id, " in abilities")
    for loot in entry.loot:
        problems += _missing(registry, "item", loot.item, " in loot")
    for source in entry.affinities:
        problems += _missing(registry, "source", source, " in affinities")
    if entry.attack:
        problems += _missing(registry, "source", entry.attack.source, " in attack")
    return problems


@_reference_problems.register
def _archetype_refs(entry: Archetype, registry: Registry) -> list[str]:
    problems: list[str] = []
    for ability_id in entry.abilities:
        ability = registry.find(Ability, ability_id)
        if ability is None:
            problems.append(f"unknown ability {ability_id!r} in abilities")
        elif ability.level != STARTING_LEVEL:
            problems.append(
                f"starting ability {ability_id!r} is level {ability.level}; "
                "starting abilities must be level 1"
            )
    for skill_id in entry.skills:
        problems += _missing(registry, "skill", skill_id, " in skills")
    for slot, item_id in entry.equipment.items():
        item = registry.find(Item, item_id)
        if item is None:
            problems.append(f"unknown item {item_id!r} in equipment")
            continue
        if item.slot != slot:
            problems.append(
                f"item {item_id!r} has slot {item.slot.value!r} but is equipped in {slot.value!r}"
            )
        if item.level > STARTING_LEVEL:
            problems.append(
                f"starting gear {item_id!r} is level {item.level} (starting gear must be level 1)"
            )
    for item_id in entry.inventory:
        problems += _missing(registry, "item", item_id, " in inventory")
    problems += _progression_problems(entry, registry)
    return problems


def _progression_problems(entry: Archetype, registry: Registry) -> list[str]:
    problems: list[str] = []
    seen = set(entry.abilities)
    for level in sorted(entry.progression):
        for ability_id in entry.progression[level]:
            where = f"progression level {level}: "
            ability = registry.find(Ability, ability_id)
            if ability is None:
                problems.append(f"{where}unknown ability {ability_id!r}")
                continue
            if ability.level > level:
                problems.append(f"{where}{ability_id!r} is level {ability.level}, above {level}")
            if ability_id in seen:
                problems.append(f"{where}{ability_id!r} listed twice")
            seen.add(ability_id)
    return problems


def _with(entry: ContentEntry, registry: Registry) -> Registry:
    """The registry as it would be with this entry in it (it may refer to itself)."""
    if registry.find(type(entry), entry.id) is entry:
        return registry
    scope = registry.copy()
    scope.put(entry)
    return scope


def entry_problems(
    entry: ContentEntry,
    registry: Registry,
    *,
    require_value: bool = True,
    report_cycles: bool = True,
) -> list[str]:
    """Everything wrong with one entry against `registry`; messages carry no id prefix.

    `report_cycles` reports status cycles the entry is part of or reaches; whole-registry
    checks turn it off and report each cycle once instead.
    """
    scope = _with(entry, registry)
    problems = _reference_problems(entry, scope)
    if isinstance(entry, Item) and require_value and entry.value is None:
        problems.append("missing value")
    if report_cycles and isinstance(entry, Status):
        problems += [
            f"status reference cycle {' -> '.join(c)}"
            for c in status_cycles(scope)
            if entry.id in c
        ]
    if isinstance(entry, Ability | Item | Creature) and not problems:
        try:
            budget = over_budget(entry, scope)
        except UnknownContentError:
            budget = None  # reported as a reference problem
        except StatusCycleError as e:
            budget = str(e) if report_cycles else None
        if budget is not None:
            problems.append(budget)
    return problems


def status_cycles(registry: Registry) -> list[tuple[str, ...]]:
    """Every distinct status -> status apply_status cycle, e.g. ('a', 'b', 'a').

    Iterative depth-first search, so long chains can't hit the recursion limit.
    """
    edges = {
        s.id: [
            e.status
            for e in s.effects
            if isinstance(e, ApplyStatusEffect) and registry.has("status", e.status)
        ]
        for s in registry.all_of(Status)
    }
    on_path, done = 1, 2
    mark: dict[str, int] = {}
    cycles: list[tuple[str, ...]] = []
    reported: set[frozenset[str]] = set()
    for root, targets in edges.items():
        if root in mark:
            continue
        mark[root] = on_path
        path = [root]
        stack = [iter(targets)]
        while stack:
            nxt = next(stack[-1], None)
            if nxt is None:
                stack.pop()
                mark[path.pop()] = done
            elif nxt not in mark:
                mark[nxt] = on_path
                path.append(nxt)
                stack.append(iter(edges[nxt]))
            elif mark[nxt] == on_path:
                cycle = (*path[path.index(nxt) :], nxt)
                if (key := frozenset(cycle)) not in reported:
                    reported.add(key)
                    cycles.append(cycle)
    return cycles


def _no_origin(kind: str, id: str) -> str:
    return ""


def iter_registry_problems(registry: Registry, origin: Origin = _no_origin) -> Iterator[str]:
    for entry in registry.entries():
        for problem in entry_problems(entry, registry, report_cycles=False):
            yield f"{origin(entry.kind, entry.id)}{entry.id}: {problem}"
    for cycle in status_cycles(registry):
        yield f"{origin('status', cycle[0])}status reference cycle {' -> '.join(cycle)}"
    for status_id in sorted(REQUIRED_STATUS_IDS):
        if not registry.has("status", status_id):
            yield f"missing required status {status_id!r}"


def registry_problems(registry: Registry, *, origin: Origin = _no_origin) -> list[str]:
    """Every problem in a complete registry, each prefixed `{origin}{id}: `."""
    return list(iter_registry_problems(registry, origin))
