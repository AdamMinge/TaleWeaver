"""Scenarios as files: the test mode's prepared situations, read from YAML."""

from pathlib import Path

import pytest
from pydantic import ValidationError
from taleweaver_server.adapters.sandbox.files import SCENARIOS_DIR, FileScenarios
from taleweaver_server.domain.sandbox import Opens

WOLVES = """
title: "Fight · two wolves"
summary: "level 1 hero, a potion"
pack: warhammer_fantasy
hero: {archetype: imperial_soldier, name: Mira}
inventory: {healing_draught: 1}
coins: 20
opens:
  fight: {foes: [{creature: wolf}, {creature: wolf}]}
"""

SHOP = """
title: "Shop · haggle and pay"
summary: "a bag to sell"
pack: warhammer_fantasy
hero: {archetype: imperial_soldier, name: Mira}
merchant: {id: haske, name: Old Haske, stock: {healing_draught: 5}}
opens: {shop: haske}
"""


def folder(tmp_path: Path, **files: str) -> FileScenarios:
    for name, text in files.items():
        (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")
    return FileScenarios(tmp_path)


def test_scenarios_load_sorted_by_id(tmp_path: Path) -> None:
    source = folder(tmp_path, shop_haggle=SHOP, fight_two_wolves=WOLVES)
    assert [s.id for s in source.all()] == ["fight_two_wolves", "shop_haggle"]
    wolves = source.get("fight_two_wolves")
    assert wolves is not None and wolves.coins == 20 and wolves.hero.level == 1
    assert wolves.opens.fight is not None and len(wolves.opens.fight.foes) == 2
    assert source.get("nope") is None


def test_a_scenario_opens_exactly_one_thing() -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        Opens()
    with pytest.raises(ValidationError, match="exactly one"):
        Opens(shop="haske", camp=True)


def test_an_unknown_key_is_refused_with_the_file_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"broken\.yaml"):
        folder(tmp_path, broken=WOLVES + "lives: 3\n")


def test_opens_command() -> None:
    assert Opens.model_validate({"fight": {"foes": [{"creature": "wolf"}]}}).command == ""
    assert Opens(shop="haske").command == "/shop haske"
    assert Opens(gear="hero").command == "/gear hero"
    assert Opens(levelup="hero").command == "/levelup hero"
    assert Opens(camp=True).command == "/camp"
    assert Opens(camp=True).kind == "camp" and Opens(shop="haske").kind == "shop"


def test_the_shipped_scenarios_all_load() -> None:
    ids = [s.id for s in FileScenarios(SCENARIOS_DIR).all()]
    assert ids == sorted(ids) and len(ids) >= 7
    assert {"fight_two_wolves", "fight_boss", "shop_haggle", "levelup_points"} <= set(ids)
