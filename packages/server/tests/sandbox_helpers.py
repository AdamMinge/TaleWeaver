"""Small test-mode scenarios on the test pack."""

from taleweaver_server.domain.sandbox import Scenario

BOSS = Scenario.model_validate(
    {
        "id": "boss",
        "title": "Fight · a boss",
        "summary": "a wolf boss",
        "pack": "base",
        "hero": {"archetype": "soldier", "name": "Mira", "level": 3},
        "inventory": {"potion": 2},
        "coins": 10,
        "opens": {"fight": {"foes": [{"creature": "wolf", "name": "Pack Leader", "boss": True}]}},
    }
)


SHOP = Scenario.model_validate(
    {
        "id": "shop",
        "title": "Shop · potions",
        "summary": "a merchant",
        "pack": "base",
        "hero": {"archetype": "soldier", "name": "Mira"},
        "coins": 30,
        "merchant": {"id": "haske", "name": "Old Haske", "stock": {"potion": 3}},
        "opens": {"shop": "haske"},
    }
)


class Scenarios:
    def all(self) -> list[Scenario]:
        return [BOSS, SHOP]

    def get(self, id: str) -> Scenario | None:
        return next((s for s in self.all() if s.id == id), None)
