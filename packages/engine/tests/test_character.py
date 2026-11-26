from engine_helpers import make_registry
from taleweaver_engine.character import (
    CharacterSheet,
    current_hp_mp,
    equipment_modifiers,
    from_archetype,
    from_creature,
    sheet_stats,
    starting_inventory,
    weapon_attack,
)
from taleweaver_engine.content import AiStyle, Archetype, Attributes, Creature, Item

SOLDIER = Attributes(might=4, agility=3, wits=1, spirit=2, presence=2)
SWORD = Item(id="sword", slot="main_hand", value=10, attack={"source": "slash", "power": 6})
RING = Item(id="ring", slot="accessory", value=10, modifiers={"speed": 2, "might": 1})


def test_from_archetype_copies_and_owns_its_lists() -> None:
    arch = Archetype(
        id="soldier",
        attributes=SOLDIER,
        skills={"melee": 2},
        abilities=["cleave"],
        equipment={"main_hand": "sword"},
        inventory=["potion", "potion"],
    )
    sheet = from_archetype(arch, "hero", "Mira")
    assert (sheet.id, sheet.name, sheet.archetype) == ("hero", "Mira", "soldier")
    assert sheet.abilities == sheet.known_abilities == ["cleave"]
    assert sheet.abilities is not arch.abilities
    assert sheet.skills is not arch.skills
    assert starting_inventory([arch, arch]) == {"potion": 4}


def test_from_creature() -> None:
    wolf = Creature(
        id="wolf",
        level=2,
        attributes=SOLDIER,
        ai="pack_hunter",
        affinities={"fire": "weak"},
        attack={"source": "pierce", "power": 8},
    )
    sheet = from_creature(wolf, "wolf#1")
    assert (sheet.name, sheet.level, sheet.creature_id, sheet.ai) == (
        "Wolf",
        2,
        "wolf",
        AiStyle.PACK_HUNTER,
    )
    assert weapon_attack(sheet, make_registry()) == wolf.attack


def test_gear_modifiers_and_stats() -> None:
    reg = make_registry(SWORD, RING)
    sheet = CharacterSheet(
        id="h", name="H", attributes=SOLDIER, equipment={"main_hand": "sword", "accessory": "ring"}
    )
    assert equipment_modifiers(sheet, reg) == {"speed": 2, "might": 1}
    assert sheet_stats(sheet, reg).max_hp == 49
    assert weapon_attack(sheet, reg) == SWORD.attack
    assert current_hp_mp(sheet, sheet_stats(sheet, reg)) == (49, 14)


def test_unknown_gear_adds_nothing() -> None:
    sheet = CharacterSheet(id="h", name="H", attributes=SOLDIER, equipment={"armor": "gone"})
    assert equipment_modifiers(sheet, make_registry()) == {}
