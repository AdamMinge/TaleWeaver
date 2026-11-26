from typing import Any

import pytest
from taleweaver_engine.effects import EFFECT_TYPES, EffectBase, parse_effect


def test_effect_round_trips_in_single_key_form() -> None:
    e = parse_effect({"damage": {"source": "fire", "power": 6, "on": "self"}})
    assert e.model_dump() == {
        "damage": {
            "on": "self",
            "source": "fire",
            "power": 6,
            "scales_with": None,
            "ignore_defense": False,
            "power_per_stack": 0,
        }
    }
    assert parse_effect(e.model_dump()) == e


def test_yaml_bare_on_key_is_read_as_on() -> None:
    assert parse_effect({"heal": {True: "self", "power": 5}}).on == "self"


def test_no_params_means_defaults() -> None:
    assert parse_effect({"escape": None}).effect_key == "escape"


@pytest.mark.parametrize("bad", [{"zap": {}}, {"heal": {"power": 1}, "x": 1}, "heal"])
def test_bad_effect_shapes_raise(bad: Any) -> None:
    with pytest.raises(ValueError):
        parse_effect(bad)


def test_modify_stat_rejects_unknown_stat_and_zero() -> None:
    with pytest.raises(ValueError):
        parse_effect({"modify_stat": {"stat": "luck", "amount": 1}})
    with pytest.raises(ValueError):
        parse_effect({"modify_stat": {"stat": "speed", "amount": 0}})


def test_all_effect_types_registered() -> None:
    assert set(EFFECT_TYPES) == {
        "damage",
        "heal",
        "apply_status",
        "remove_status",
        "modify_stat",
        "shield",
        "timeline_shift",
        "restore_resource",
        "revive",
        "escape",
    }


def test_duplicate_key_is_rejected() -> None:
    with pytest.raises(TypeError):

        class Again(EffectBase, key="heal"):
            pass
