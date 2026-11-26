import pytest
from pydantic import ValidationError
from taleweaver_engine.content import AiStyle, Item, Skill, Trigger, parse_entry


def test_name_defaults_to_title_case_id() -> None:
    entry = parse_entry({"kind": "skill", "id": "melee_basic", "attribute": "might"})
    assert entry.name == "Melee Basic"


def test_consumable_requires_use_and_only_consumables_have_it() -> None:
    with pytest.raises(ValueError):
        Item(id="p", slot="consumable", value=1)
    with pytest.raises(ValueError):
        Item(
            id="s",
            slot="main_hand",
            value=1,
            use={"target": "self", "effects": [{"heal": {"power": 1}}]},
        )


def test_creature_ai_accepts_both_yaml_shapes() -> None:
    base = {"kind": "creature", "id": "w", "level": 1, "attributes": {}}
    assert parse_entry(base | {"ai": {"style": "brute"}}).ai == AiStyle.BRUTE  # type: ignore[union-attr]
    assert parse_entry(base | {"ai": "caster"}).ai == AiStyle.CASTER  # type: ignore[union-attr]


def test_trigger_yaml_shorthand() -> None:
    t = Trigger.model_validate({"on_hit": {"damage": {"source": "fire", "power": 2}}})
    assert t.event == "on_hit"


def test_entries_are_frozen() -> None:
    s = Skill(id="a", attribute="wits")
    with pytest.raises(ValidationError):
        s.name = "x"  # type: ignore[misc]


def test_unknown_kind() -> None:
    with pytest.raises(ValueError, match="unknown content kind"):
        parse_entry({"kind": "spell", "id": "x"})


def test_coins_range_checked() -> None:
    with pytest.raises(ValueError):
        parse_entry({"kind": "creature", "id": "w", "level": 1, "attributes": {}, "coins": [5, 2]})
