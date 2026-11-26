import pytest
from engine_helpers import make_registry
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Attributes, Item
from taleweaver_engine.equipment import (
    EquipmentError,
    StatChange,
    can_equip,
    equip,
    preview,
    unequip,
    use_outside_combat,
)

SOLDIER = Attributes(might=4, agility=3, wits=1, spirit=2, presence=2)
PADDED = Item(id="padded", slot="armor", value=5, modifiers={"max_hp": 10})
CURSED = Item(id="cursed", slot="armor", value=5, modifiers={"max_hp": -20})
SWORD = Item(id="sword", slot="main_hand", value=10, attack={"source": "slash", "power": 6})
PLATE = Item(id="plate", slot="armor", level=3, value=50)
POTION = Item(
    id="potion",
    slot="consumable",
    value=10,
    use={"target": "self", "effects": [{"heal": {"power": 20}}]},
)
BOMB = Item(
    id="bomb",
    slot="consumable",
    value=10,
    use={"target": "one_enemy", "effects": [{"damage": {"source": "fire", "power": 8}}]},
)
REG = make_registry(PADDED, CURSED, SWORD, PLATE, POTION, BOMB)


def hero(**update: object) -> CharacterSheet:
    return CharacterSheet(id="h", name="Mira", attributes=SOLDIER).model_copy(update=update)


def test_equip_keeps_hp_missing_and_returns_new_sheet() -> None:
    sheet = hero(hp=30)
    result = equip(sheet, PADDED, REG)
    assert result.sheet.hp == 40
    assert result.sheet.equipment == {"armor": "padded"}
    assert result.displaced is None
    assert (sheet.hp, sheet.equipment) == (30, {})


def test_equip_returns_what_it_displaced_and_unequip_empties() -> None:
    worn = equip(hero(), PADDED, REG).sheet
    assert equip(worn, CURSED, REG).displaced == "padded"
    off = unequip(worn, "armor", REG)
    assert (off.sheet.equipment, off.displaced) == ({}, "padded")
    assert unequip(hero(), "armor", REG).displaced is None


def test_equip_refuses_and_leaves_sheet_untouched() -> None:
    sheet = hero(hp=15)
    with pytest.raises(EquipmentError, match="Mira is too hurt for that change of gear"):
        equip(sheet, CURSED, REG)
    assert (sheet.hp, sheet.equipment) == (15, {})


def test_can_equip_level_gate_and_unwearable() -> None:
    assert can_equip(hero(), PLATE) == "needs level 3 (Mira is L1)"
    assert can_equip(hero(), POTION) == "Potion can't be worn"
    assert can_equip(hero(), SWORD) is None
    with pytest.raises(EquipmentError, match="needs level 3"):
        equip(hero(), PLATE, REG)


def test_preview_lists_only_changes() -> None:
    assert preview(hero(), SWORD, REG) == [StatChange("Attack", "—", "slash 6")]
    assert preview(hero(), PADDED, REG) == [StatChange("Max hp", "44", "54")]


def test_use_potion_caps_and_full_health_errors() -> None:
    sheet = hero(hp=40)
    used = use_outside_combat(sheet, POTION, REG)
    assert (used.hp_gained, used.mp_gained, used.text, used.sheet.hp) == (4, 0, "+4 HP", None)
    assert sheet.hp == 40
    with pytest.raises(EquipmentError, match="Mira is already at full health"):
        use_outside_combat(used.sheet, POTION, REG)


def test_bomb_is_fight_only() -> None:
    with pytest.raises(EquipmentError, match="Bomb can only be used in a fight"):
        use_outside_combat(hero(hp=10), BOMB, REG)


def test_cannot_use_gear() -> None:
    with pytest.raises(EquipmentError, match="Sword can't be used"):
        use_outside_combat(hero(), SWORD, REG)
