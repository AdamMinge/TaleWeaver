"""Small registries for engine tests: always valid at the base (guard, broken, four sources)."""

from taleweaver_engine.content import ContentEntry, DamageCategory, Source, Status
from taleweaver_engine.registry import Registry

BASE_ENTRIES: tuple[ContentEntry, ...] = (
    Status(id="guard", negative=False, modifiers={"defense": 4, "resistance": 4}),
    Status(id="broken", modifiers={"damage_taken_pct": 25}),
    Source(id="slash", category=DamageCategory.PHYSICAL),
    Source(id="pierce", category=DamageCategory.PHYSICAL),
    Source(id="blunt", category=DamageCategory.PHYSICAL),
    Source(id="fire", category=DamageCategory.MAGICAL),
)


def make_registry(*entries: ContentEntry) -> Registry:
    registry = Registry()
    for entry in (*BASE_ENTRIES, *entries):
        registry.add(entry)
    return registry
