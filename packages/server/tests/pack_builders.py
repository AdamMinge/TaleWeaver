"""Tiny packs as text, for publishing tests."""

from taleweaver_engine.packs import PackFiles

BASE_ENTRIES = """
- {kind: status, id: guard, negative: false, modifiers: {defense: 4}}
- {kind: status, id: broken, modifiers: {damage_taken_pct: 25}}
- {kind: source, id: slash, category: physical}
- {kind: source, id: fire, category: magical}
- {kind: skill, id: melee, attribute: might}
- {kind: item, id: sword, slot: main_hand, value: 10, attack: {source: slash, power: 4}}
- {kind: item, id: potion, slot: consumable, value: 8, use: {target: self, effects: [{heal: {power: 10}}]}}
- kind: archetype
  id: soldier
  attributes: {might: 4, agility: 3}
  skills: {melee: 2}
  equipment: {main_hand: sword}
  inventory: [potion, potion]
- {kind: archetype, id: scout, attributes: {agility: 4}}
"""

CREATURE_ENTRIES = """
- {kind: skill, id: persuade, name: Persuade, attribute: presence}
- {kind: skill, id: melee_fencing, name: Melee (Fencing), attribute: agility}
- {kind: item, id: pebble, slot: misc, value: 0}
- {kind: item, id: mail, slot: armor, value: 20, modifiers: {max_hp: 10}}
- {kind: item, id: axe, slot: main_hand, value: 12, attack: {source: slash, power: 6}}
- {kind: item, id: greataxe, name: Great Axe, slot: main_hand, level: 3, value: 30, attack: {source: slash, power: 9}}
- kind: ability
  id: cleave
  description: Strikes every foe.
  cost: {mp: 2, cooldown: 2}
  target: all_enemies
  effects: [{damage: {source: slash, power: 3}}]
- {kind: status, id: stun, duration: 1, skip_turn: true}
- kind: ability
  id: howl
  cost: {cooldown: 2}
  target: one_enemy
  effects: [{damage: {source: slash, power: 1}}, {apply_status: {status: stun}}]
- kind: creature
  id: howler
  level: 1
  attributes: {might: 1, agility: 4}
  abilities: [howl]
  attack: {source: slash, power: 1}
  ai: caster
- {kind: item, id: bandage, slot: consumable, value: 3, use: {target: self, effects: [{heal: {power: 4}}]}}
- kind: creature
  id: wolf
  level: 1
  attributes: {might: 1, agility: 1}
  attack: {source: slash, power: 1}
  affinities: {fire: weak}
  loot: [{item: potion, chance: 100}]
  coins: [5, 5]
- kind: creature
  id: alpha
  name: Alpha Wolf
  level: 5
  attributes: {might: 8, agility: 6}
  attack: {source: slash, power: 14}
- kind: creature
  id: cub
  level: 1
  attributes: {might: 1, agility: 9}
  attack: {source: slash, power: 3}
  ai: pack_hunter
"""
FIGHT_ENTRIES = BASE_ENTRIES + CREATURE_ENTRIES  # the base pack with wolves to fight


def pack_files(
    pack_id: str = "base",
    *,
    extends: str = "",
    entries: str = BASE_ENTRIES,
    setting: str = "# A world",
    currency: str = "",
    version: int = 1,
) -> PackFiles:
    manifest = f"schema_version: 1\nid: {pack_id}\nname: {pack_id.title()}\nversion: {version}\n"
    if extends:
        manifest += f"extends: [{extends}]\n"
    if currency:
        manifest += f"currency: {currency}\n"
    return PackFiles(manifest=manifest, entries={"core.yaml": entries}, setting=setting)
