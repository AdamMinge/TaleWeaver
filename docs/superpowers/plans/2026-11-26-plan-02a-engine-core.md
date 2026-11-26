# Plan 2a: Engine Core — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the pure rules engine (`taleweaver_engine`) minus combat:
- dice, stats and checks
- effects, content models, the registry and the power budget
- content validation, and the pack format with layering
- the two built-in packs, converted from InfinityRoll
- character sheets and gear, progression and levelling
- prices, haggling and the new reward size tiers

**Architecture:** This is milestone 2 of the spec (Section 16), split in two. Plan 2b adds
timeline combat, the enemy policy, the sim and the encounter rating on top of this.

The engine is pure: it does no file, network or database I/O. Packs come in as **text**
(a `PackFiles` value), and the server reads them from disk, zip or database.

InfinityRoll's `src/infinityroll/rules/` and `content/` are the **reference for numbers
and behaviour**. The code here is new.

The big structural change from InfinityRoll: **sheet functions are pure.** They take a
sheet and return a new sheet, and never mutate their input. The server relies on this to
commit or roll back a turn.

**Tech Stack:** Python ≥3.12, pydantic 2, PyYAML (`yaml.safe_load` only), and pytest.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md` (Section 7 is the
authority, Section 18 #1 covers strict amounts, and Section 9 the parity list).

## Global Constraints

- **Engine purity:**
  - `taleweaver_engine` imports no TaleWeaver package and does no I/O.
  - It only parses texts handed to it.
  - `random` is used only in `taleweaver_engine.dice`.
  - `yaml` is used only in `taleweaver_engine.packs`. Add this row to
    `tests/confinement.py` `RULES`: `"yaml": ["taleweaver_engine.packs"]`.
- **Immutability:**
  - Content models (everything in `content.py` and `effects.py`) are frozen pydantic
    models with `extra="forbid"`.
  - Functions taking a `CharacterSheet` return a new sheet and never mutate the input,
    nor any dict or list inside it.
- **Errors:** every expected failure raises a named domain error:
  - `UnknownContentError`
  - `PackError`
  - `StatusCycleError`
  - `EquipmentError`
  - `ProgressionError`

  The messages are written for a player or pack author, never as raw tracebacks.
- **Extension points:**
  - A new effect type is one subclass with `key=...`, plus one `effect_cost` rule.
  - A new content kind is one model plus one `CONTENT_KINDS` row.
  - Nothing else changes.
- **Numbers:** every number below is copied from InfinityRoll and is binding unless it is
  marked **new**.
- **Built-in packs:** `warhammer_fantasy` (the default) and `witcher` live in
  `packages/server/src/taleweaver_server/builtin_packs/<id>/`.
- **Never read InfinityRoll's `config.yml`.** The converter only opens `pack.yml`,
  `*.yaml` and `setting.md`.
- **Gates:**
  - `uv run pytest -q` stays green, and every task's completion run is the **full**
    suite.
  - Add `"tools"` to mypy `files`, and add `pyyaml>=6.0` (engine) and
    `types-PyYAML>=6.0` (dev).
- **Commit messages** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A broken pack with problems in several files** (a YAML syntax error in one file, a
   bad field in another, a dangling reference in a third) reports **every** problem in
   one `PackError`. Each problem is prefixed `pack/file: id:`, not just the first one or a
   traceback (Task 5).
2. **`extends` cycles and missing parents** (`a → b → a`, or a parent not provided) give
   a clear `PackError`, not a `RecursionError` (Task 5).
3. **A status that applies itself, directly or through others,** is reported as a cycle,
   and budget pricing raises `StatusCycleError` instead of recursing forever (Tasks 3 and
   4).
4. **Callers keep their original sheet:** after any failed `equip`, `apply_plan` or
   `use_outside_combat`, the caller's sheet is unchanged, and so is it after a successful
   call (Tasks 7 and 8).
5. **Dice state survives a JSON round trip,** because the server stores it in a JSONB
   column. A restored `Dice` continues the exact same sequence (Task 1).

---

## File Structure

```
packages/engine/src/taleweaver_engine/
  dice.py          Dice, RollRecord, DiceSnapshot
  stats.py         Attribute, Attributes, DerivedStats, derive, scaling_bonus, heal_amount
  checks.py        DCTier, Outcome, classify, CheckResult, resolve_check, OpposedResult, resolve_opposed
  effects.py       EffectBase + 11 effect types, EFFECT_TYPES, parse_effect, Effect, ALL_NEGATIVE
  content.py       enums, Source … Archetype, CONTENT_KINDS, parse_entry, ContentEntry
  registry.py      Registry, UnknownContentError, GUARD_STATUS, BROKEN_STATUS, REQUIRED_STATUS_IDS
  cost_tables.py   MODIFIER_COST, TARGET_MULT, AFFINITY_COST, budget_for
  budget.py        effect_cost, status_cost_per_turn, cost_of, CostBreakdown, check_budget, StatusCycleError
  validation.py    entry_problems, status_cycles, registry_problems
  packs/__init__.py  re-exports
  packs/manifest.py  PackManifest
  packs/files.py     PackFiles, pack_fingerprint
  packs/parse.py     ParsedPack, parse_pack, PackError
  packs/resolve.py   PackRef, ResolvedPack, resolve_pack
  character.py     CharacterSheet, from_archetype, from_creature, equipment_modifiers, sheet_stats,
                   effective_attribute, current_hp_mp, weapon_attack, starting_inventory
  equipment.py     EquipmentError, StatChange, Equipped, Used, can_equip, equip, unequip,
                   stat_numbers, preview, preview_unequip, usable_outside_combat, use_outside_combat
  progression.py   constants, ProgressionError, xp_to_next, add_xp, spend_attribute_point,
                   spend_skill_point, learnable, learn_ability
  levelling.py     LevelPlan, apply_plan, spendable, auto_build
  economy/prices.py   power_price, price_of, buy_price, sell_price, coin_drop
  economy/haggle.py   HAGGLE_SKILL, HAGGLE_PCT, TIER_BY_ATTITUDE, haggle_bonus, best_haggler, haggle
  economy/rewards.py  RewardTier, RewardTables, DEFAULT_REWARDS, coin_amount, xp_amount, reward_item
packages/engine/tests/   test_<module>.py per module; conftest.py with small registry builders
packages/server/src/taleweaver_server/adapters/packs/__init__.py, files.py   read_pack_dir
packages/server/src/taleweaver_server/builtin_packs/{warhammer_fantasy,witcher}/   converted data
packages/server/tests/test_pack_files.py
tools/convert_infinityroll_pack.py
tests/test_builtin_packs.py   both packs resolve with zero problems
```

`packages/engine/tests/conftest.py` provides
`make_registry(*entries: ContentEntry) -> Registry`, which always includes the required
`guard` and `broken` statuses and the sources `slash`, `pierce`, `blunt` (physical) and
`fire` (magical). Tests build content inline with it.

---

### Task 1: Dice, stats and checks

**Files:** create `dice.py`, `stats.py` and `checks.py`. Tests go in
`packages/engine/tests/test_dice.py`, `test_stats.py` and `test_checks.py`.

**Interfaces (Produces):**
- **`dice.py`:**
  - `RollRecord(label: str, sides: int, result: int)`, frozen.
  - `DiceSnapshot = dict[str, Any]`: JSON-safe, with keys `version`, `internal` (a list
    of ints) and `gauss`.
  - `class Dice`:
    - `__init__(seed: int | None = None)`
    - `history: list[RollRecord]`
    - `d(sides: int, label: str = "") -> int`, a uniform 1..sides
    - `d20(label="") -> int`
    - `percent(chance: int, label="") -> bool`, which **always** rolls one d100, even at
      0 or 100, and is true when the roll is ≤ chance
    - `variance(value: float, pct: int = 10) -> float`, uniform in
      [value·(1−pct/100), value·(1+pct/100)]
    - `snapshot() -> DiceSnapshot`
    - `@classmethod restore(snapshot: DiceSnapshot) -> Dice`, with an empty history
- **`stats.py`:**
  - `Attribute` (StrEnum): might, agility, wits, spirit, presence.
  - `Attributes`, each attribute 0..10, defaulting to 1, with `get(attr) -> int`.
  - `DerivedStats`: `max_hp`, `max_mp`, `defense`, `resistance`, `evasion`, `speed`,
    `damage_taken_pct`.
  - `DERIVED_KEYS` and `MODIFIER_KEYS` (attribute names plus derived keys).
  - `derive(attrs, level, modifiers: Mapping[str,int] = {}) -> DerivedStats`:
    - Each attribute is first `max(0, attr + mod)`.
    - The base values are:
      - `max_hp = 20 + 5·might + 4·level`
      - `max_mp = 5 + 3·spirit + wits + 2·level`
      - `defense = might // 2`
      - `resistance = spirit // 2`
      - `evasion = 6 + agility`
      - `speed = 10 + 2·agility`
      - `damage_taken_pct = 0`
    - Then the derived modifiers are added.
    - Floors: `speed` ≥ 1, `damage_taken_pct` is unfloored, and the others are ≥ 0.
  - `scaling_bonus(attribute) -> int` gives `2·attribute`.
  - `heal_amount(power, attribute | None) -> int` gives
    `power + scaling_bonus(attribute)`, or just `power` when there's no attribute.
- **`checks.py`:**
  - `DCTier` (IntEnum): EASY 8, MODERATE 12, HARD 16, VERY_HARD 20, HEROIC 24.
  - `Outcome` (StrEnum): critical, success, partial, fail.
  - `classify(natural, total, dc) -> Outcome`, in this order:
    1. natural 1 is **fail**
    2. natural 20, or total ≥ dc+10, is **critical**
    3. total ≥ dc is **success**
    4. total ≥ dc−3 is **partial**
    5. anything else is **fail**
  - `CheckResult(natural, attribute, skill_rank, total, dc, outcome)`, frozen.
  - `resolve_check(dice, attribute, skill_rank, dc, label="") -> CheckResult`, where
    total = d20 + attribute + rank.
  - `OpposedResult(attacker_total, defender_total, attacker_wins)`.
  - `resolve_opposed(dice, attacker: tuple[int,int], defender: tuple[int,int], label="")`:
    the attacker rolls first and wins only when strictly greater.

- [ ] **Step 1: Write the failing tests**

```python
# test_dice.py
def test_same_seed_same_rolls():
    a, b = Dice(7), Dice(7)
    assert [a.d(6) for _ in range(20)] == [b.d(6) for _ in range(20)]

def test_snapshot_survives_json_and_continues_the_sequence():
    d = Dice(42); [d.d20() for _ in range(5)]
    snap = json.loads(json.dumps(d.snapshot()))
    expected = [d.d20() for _ in range(10)]
    restored = Dice.restore(snap)
    assert [restored.d20() for _ in range(10)] == expected

def test_percent_always_rolls_once():
    d = Dice(1); d.percent(0); d.percent(100)
    assert [r.sides for r in d.history] == [100, 100]

def test_variance_bounds():
    d = Dice(3); assert all(90 <= d.variance(100) <= 110 for _ in range(200))
```

```python
# test_stats.py
SOLDIER = Attributes(might=4, agility=3, wits=1, spirit=2, presence=2)

def test_derive_level_one():
    assert derive(SOLDIER, 1) == DerivedStats(max_hp=44, max_mp=14, defense=2, resistance=1,
                                              evasion=9, speed=16, damage_taken_pct=0)

def test_modifiers_and_floors():
    s = derive(SOLDIER, 1, {"agility": -9, "speed": -50, "damage_taken_pct": -10})
    assert (s.evasion, s.speed, s.damage_taken_pct) == (6, 1, -10)

def test_heal_amount():
    assert heal_amount(10, 3) == 16 and heal_amount(10, None) == 10
```

```python
# test_checks.py
@pytest.mark.parametrize(("nat", "total", "dc", "out"), [
    (1, 40, 12, "fail"), (20, 5, 12, "critical"), (10, 22, 12, "critical"),
    (10, 12, 12, "success"), (10, 9, 12, "partial"), (10, 8, 12, "fail")])
def test_classify(nat, total, dc, out):
    assert classify(nat, total, dc) == Outcome(out)

def test_opposed_tie_goes_to_defender():
    class Fixed(Dice):
        def d(self, sides, label=""): return 10
    assert resolve_opposed(Fixed(0), (2, 1), (2, 1)).attacker_wins is False
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `uv run pytest packages/engine -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement the three modules**

`snapshot` and `restore` convert the `random.getstate()` tuple to and from lists.

- [ ] **Step 4: Run the full suite and check that it passes**

Run: `uv run pytest -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(engine): seeded dice with JSON snapshots, stats and d20 checks"
```

---

### Task 2: Effects, content models and the registry

**Files:** create `effects.py`, `content.py`, `registry.py` and
`packages/engine/tests/conftest.py`. Tests go in `test_effects.py`, `test_content.py`
and `test_registry.py`.

**Interfaces:**
- Consumes: `Attribute`, `Attributes` and `MODIFIER_KEYS` (Task 1).
- Produces:
  - **`EffectBase`:**
    - frozen, with `extra="forbid"`
    - `on: Literal["target","self"] = "target"`
    - `ClassVar effect_key`
    - subclasses register themselves with `class X(EffectBase, key="…")` into
      `EFFECT_TYPES: dict[str, type[EffectBase]]`, and a duplicate key raises `TypeError`
    - it serialises to the single-key form `{key: {fields}}`
  - **The effect types,** with fields and defaults exactly as InfinityRoll:
    - `damage`: `source: str`, `power` ≥0 = 0, `scales_with: Attribute|None`,
      `ignore_defense = False`, `power_per_stack` ≥0 = 0
    - `heal`: `power` ≥0, `scales_with`
    - `apply_status`: `status`, `chance` 1..100 = 100, `duration` ≥1 or None
    - `remove_status`: `status`, where `ALL_NEGATIVE = "all_negative"` removes every
      negative status
    - `modify_stat`: `stat` ∈ `MODIFIER_KEYS`, a non-zero `amount`, `duration` ≥1 = 3
    - `shield`: `amount` ≥0, `scales_with`, `duration` = 3
    - `timeline_shift`: `amount: int`
    - `restore_resource`: `resource: Literal["mp"]`, `amount` ≥0
    - `revive`: `hp_pct` 1..100
    - `escape`: no fields
  - **`parse_effect(v) -> EffectBase`:**
    - takes a single-key mapping
    - an unknown key raises `ValueError("unknown effect key 'x'")`
    - a `None` parameter becomes `{}`
    - a YAML `True` key becomes `on`, because YAML 1.1 reads a bare `on:` as true
  - **`Effect = Annotated[EffectBase, BeforeValidator(parse_effect), SerializeAsAny()]`**
  - **Enums:**
    - `Targeting`: self, one_enemy, all_enemies, one_ally, all_allies, random_enemy
    - `Slot`: main_hand, off_hand, armor, accessory, consumable, misc
    - `Affinity`: weak, normal, resist, immune, absorb
    - `DamageCategory`: physical, magical
    - `AiStyle`: default, pack_hunter, brute, caster. This is an enum, where InfinityRoll
      used a checked string.
  - **Models:** all frozen, with `extra="forbid"`. `id: str`, and when `name` is blank it
    is filled in **before** validation as `id.replace("_"," ").title()`.
    - `Source`: `kind="source"`, `category: DamageCategory`
    - `Skill`: `attribute`
    - `Status`:
      - `negative = True`
      - `stacking`: `"refresh" | "stack_duration" | "intensity"`, default `"refresh"`
      - `max_stacks` ≥1 = 1, `duration` ≥1 = 1
      - `tick`: `"turn_start" | "turn_end" | "none"`, default `"none"`
      - `effects: list[Effect]`
      - `modifiers` (keys checked against `MODIFIER_KEYS`)
      - `skip_turn = False`
    - `Cost`: `mp` and `hp` ≥0, `delay` ≥`MIN_DELAY = 50` = 100, `cooldown` ≥0
    - `Ability`: `level` ≥1, `description`, `cost`, `target: Targeting`,
      `effects` (at least one)
    - `Attack`: `source`, `power` ≥0, `scales_with = MIGHT`
    - `Trigger`: `event` (on_hit, on_struck, turn_start or turn_end) and `effect`. The
      YAML shorthand `{on_hit: {damage: …}}` is accepted.
    - `UseSpec`: `target`, `effects`, `delay` ≥50 = 80
    - `Item`:
      - `level` ≥1, `slot`
      - `attack`, `modifiers`, `triggers`, `grants`
      - `use`, which is required exactly when `slot == consumable`
      - `value: int | None` ≥0
    - `LootEntry`: `item`, `chance` 1..100
    - `Creature`:
      - `level` ≥1, `attributes`, `affinities: dict[str, Affinity]`
      - `abilities`, `attack`
      - `ai: AiStyle = default`, read from YAML `ai: {style: x}` or `ai: x`
      - `loot`
      - `coins: tuple[int,int] | None` with 0 ≤ min ≤ max
      - `description`
    - `Archetype`:
      - `attributes`, `skills` (rank 0..5), `abilities`
      - `equipment: dict[Slot,str]`, `inventory: list[str]`
      - `progression: dict[int(2..20), list[str]]`
  - **`ContentEntry`** is the union of the seven models.
  - **`CONTENT_KINDS: dict[str, type]`** maps `source`, `skill`, `status`, `ability`,
    `item`, `creature` and `archetype` to their models.
  - **`parse_entry(data: Mapping) -> ContentEntry`** raises `ValueError` for an unknown
    `kind`.
  - **`registry.py`:**
    - Status ids: `GUARD_STATUS="guard"`, `BROKEN_STATUS="broken"`, and
      `REQUIRED_STATUS_IDS`.
    - `UnknownContentError(KeyError)`, with `.kind`, `.id` and the message
      `unknown item: 'x'`.
    - `Registry`:
      - `add(entry)` raises `ValueError` on a duplicate kind and id.
      - `get[T](kind: type[T], id) -> T`, which raises `UnknownContentError`.
      - `find[T](kind, id) -> T | None`.
      - `all_of[T](kind) -> list[T]`, in insertion order.
      - `has(kind: str, id) -> bool`.
      - `copy() -> Registry`: a new index sharing the frozen entries.
      - `len(registry)`, the total number of entries.

- [ ] **Step 1: Write the failing tests**

```python
# test_effects.py
def test_effect_round_trips_in_single_key_form():
    e = parse_effect({"damage": {"source": "fire", "power": 6, "on": "self"}})
    assert e.model_dump() == {"damage": {"on": "self", "source": "fire", "power": 6,
        "scales_with": None, "ignore_defense": False, "power_per_stack": 0}}
    assert parse_effect(e.model_dump()) == e

def test_yaml_bare_on_key_is_read_as_on():
    assert parse_effect({"heal": {True: "self", "power": 5}}).on == "self"

@pytest.mark.parametrize("bad", [{"zap": {}}, {"heal": {"power": 1}, "x": 1}, "heal"])
def test_bad_effect_shapes_raise(bad):
    with pytest.raises(ValueError):
        parse_effect(bad)

def test_modify_stat_rejects_unknown_stat_and_zero():
    with pytest.raises(ValueError): parse_effect({"modify_stat": {"stat": "luck", "amount": 1}})
    with pytest.raises(ValueError): parse_effect({"modify_stat": {"stat": "speed", "amount": 0}})
```

```python
# test_content.py
def test_name_defaults_to_title_case_id():
    assert parse_entry({"kind": "skill", "id": "melee_basic", "attribute": "might"}).name == "Melee Basic"

def test_consumable_requires_use_and_only_consumables_have_it():
    with pytest.raises(ValueError): Item(id="p", slot="consumable", value=1)
    with pytest.raises(ValueError): Item(id="s", slot="main_hand", value=1,
        use={"target": "self", "effects": [{"heal": {"power": 1}}]})

def test_creature_ai_accepts_both_yaml_shapes():
    base = {"kind": "creature", "id": "w", "level": 1, "attributes": {}}
    assert parse_entry(base | {"ai": {"style": "brute"}}).ai == AiStyle.BRUTE
    assert parse_entry(base | {"ai": "caster"}).ai == AiStyle.CASTER

def test_entries_are_frozen():
    s = Skill(id="a", attribute="wits")
    with pytest.raises(ValidationError): s.name = "x"

def test_unknown_kind():
    with pytest.raises(ValueError, match="unknown content kind"): parse_entry({"kind": "spell", "id": "x"})
```

```python
# test_registry.py
def test_get_find_all_of_and_errors():
    r = Registry(); s = Skill(id="a", attribute="wits"); r.add(s)
    assert r.get(Skill, "a") is s and r.find(Skill, "b") is None and r.all_of(Skill) == [s]
    with pytest.raises(ValueError): r.add(s)
    with pytest.raises(UnknownContentError) as e: r.get(Item, "x")
    assert (e.value.kind, e.value.id) == ("item", "x")

def test_copy_is_independent():
    r = Registry(); c = r.copy(); c.add(Skill(id="a", attribute="wits"))
    assert len(r) == 0 and len(c) == 1
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `uv run pytest packages/engine -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement the three modules and `conftest.make_registry`**

- [ ] **Step 4: Run the full suite and check that it passes**

Run: `uv run pytest -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(engine): effect blocks, content models and the registry"
```

---

### Task 3: The power budget

**Files:** create `cost_tables.py` and `budget.py`, with tests in `test_budget.py`.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - **`MODIFIER_COST`:** each attribute 2.0, `max_hp` 0.25, `max_mp` 0.3, `defense` 1.5,
    `resistance` 1.5, `evasion` 1.0, `speed` 1.0, `damage_taken_pct` 0.2.
  - **`TARGET_MULT`:** self, one_enemy and one_ally 1.0; random_enemy 0.8; all_enemies
    and all_allies 1.5.
  - **`AFFINITY_COST`:** weak −4, normal 0, resist 4, immune 8, absorb 10.
  - **`budget_for(kind, level)`:** ability 10+4L, item 6+4L, creature 20+14L.
  - **`StatusCycleError(ValueError)`** with `.path`.
  - **`status_cost_per_turn(status, registry, _path=()) -> float`:** modifier costs, plus
    effect costs, plus 10 when `skip_turn`. Revisiting a status on the path raises
    `StatusCycleError`.
  - **`effect_cost(effect, registry, _path=()) -> float`,** a `functools.singledispatch`
    with one rule per type:
    - damage: power·1 + power_per_stack·3, + 3 if ignore_defense
    - heal: power·0.8
    - apply_status: per-turn cost · (duration or the status's duration) · chance/100
    - remove_status: 8 for `all_negative`, else 4
    - modify_stat: MODIFIER_COST[stat] · |amount| · duration
    - shield: amount·0.8
    - timeline_shift: |amount|/10
    - restore_resource: amount
    - revive: 10 + hp_pct/5
    - escape: 6
  - **`CostBreakdown(total: float, lines: list[str])`**
  - **`cost_of(entry: Ability|Item|Creature, registry) -> CostBreakdown`:**
    - **Ability:**
      - gross = target effects · TARGET_MULT + `on: self` effects ·1, plus a fast-delay
        charge of max(0,(100−delay)/10)
      - refund = mp·0.8 + hp·0.6 + max(0,(delay−100)/10) + cooldown·2, capped at 0.5·gross
      - total = gross − refund
    - **Item:** attack power, + modifier costs, + each trigger's effect cost, + 0.5 · each
      granted ability's cost, + for `use`, 0.5·(effects cost + fast-delay charge).
    - **Creature:** 2·(sum of attributes), + 0.5 · each ability's cost, + affinity costs,
      + attack power.
  - **`check_budget(entry, registry) -> str | None`:** returns
    `"{id}: {total:.1f}/{budget:.1f} points, over budget ({lines joined by '; '})"`, or
    None when total ≤ budget + 1e-9.

- [ ] **Step 1: Write the failing tests**

```python
# test_budget.py
def test_every_effect_type_has_a_cost_rule(registry):          # registry from make_registry()
    samples = {"damage": {"source": "fire"}, "heal": {"power": 1}, "apply_status": {"status": "guard"},
        "remove_status": {"status": "all_negative"}, "modify_stat": {"stat": "speed", "amount": 1},
        "shield": {"amount": 1}, "timeline_shift": {"amount": 10},
        "restore_resource": {"resource": "mp", "amount": 1}, "revive": {"hp_pct": 50}, "escape": {}}
    assert set(samples) == set(EFFECT_TYPES)
    for key, params in samples.items():
        assert effect_cost(parse_effect({key: params}), registry) >= 0

def test_ability_cost_with_refund_cap():
    # fireball: 12 fire to all enemies (×1.5 = 18), mp 30 → refund 24 capped at 9
    ...assert cost_of(fireball, reg).total == pytest.approx(9.0)

def test_item_use_is_half_price():
    # potion: heal 20 on self, delay 80 → 0.5·(16 + 2) = 9
    ...assert cost_of(potion, reg).total == pytest.approx(9.0)

def test_creature_cost():
    # wolf: attributes 4+5+1+1+1=12 → 24; fire weak −4; attack 8 → 28
    ...assert cost_of(wolf, reg).total == pytest.approx(28.0)

def test_status_cycle_raises():
    # a applies b, b applies a
    with pytest.raises(StatusCycleError) as e:
        status_cost_per_turn(reg.get_status("a"), reg)
    assert e.value.path == ("a", "b", "a")

def test_check_budget_message():
    # a level-1 ability costing 20 > 14
    assert check_budget(big, reg).startswith("big: 20.0/14.0 points, over budget (")
```

The test writes out the `...` setup lines by building each entry inline with
`make_registry`. The comments give the exact inputs.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(engine): power budget with per-effect cost rules`

---

### Task 4: Content validation

**Files:** create `validation.py`, with tests in `test_validation.py`.

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces:
  - **`entry_problems(entry, registry, *, require_value: bool = True) -> list[str]`**
    returns messages without the id prefix. The checks are InfinityRoll's:
    - **References:** unknown source or status in any effect (`all_negative` is exempt).
      For items, also check the attack source, triggers, use effects and grants. For
      creatures, check abilities, loot items, affinity sources and the attack source.
      For archetypes, check abilities, skills, equipment and inventory.
    - **Archetypes:**
      - starting abilities must be level 1
      - an equipment item's slot must match the slot it's worn in
      - starting gear must be level 1
      - progression abilities must exist, have a level ≤ their progression level, and
        not repeat
    - **Items:** `missing value` when `require_value` is set and `value is None`.
      GM-made items pass `False`.
    - **Budget:** `check_budget` runs for abilities, items and creatures only when the
      entry has no reference problem. A `StatusCycleError` is skipped here because it's
      reported by `status_cycles`.
  - **`status_cycles(registry) -> list[tuple[str, ...]]`:** every distinct
    apply_status cycle, for example `("a","b","a")`. It uses an iterative DFS, never
    recursion.
  - **`registry_problems(registry, *, origin: Callable[[str,str], str] = lambda k,i: "") -> list[str]`:**
    - Each entry's problems become `f"{origin(kind,id)}{id}: {msg}"`.
    - Then each cycle as `status reference cycle a -> b -> a`.
    - Then `missing required status 'guard'` or `'broken'`.

- [ ] **Step 1: Write the failing tests**

```python
def test_dangling_references_are_named():
    reg = make_registry(Ability(id="zap", target="one_enemy",
                                effects=[{"damage": {"source": "lightning", "power": 1}}]))
    assert registry_problems(reg) == ["zap: unknown source 'lightning'"]

def test_cycle_reported_once_and_budget_skipped():
    reg = make_registry(status("a", applies="b"), status("b", applies="a"))
    assert registry_problems(reg) == ["status reference cycle a -> b -> a"]

def test_required_statuses():
    assert "missing required status 'guard'" in registry_problems(Registry())

def test_archetype_gear_slot_mismatch():
    ...assert "item 'buckler' has slot 'off_hand' but is equipped in 'main_hand'" in problems

def test_gm_items_need_no_value():
    item = Item(id="gen:charm", slot="accessory", modifiers={"wits": 1})
    assert entry_problems(item, make_registry(), require_value=False) == []
    assert entry_problems(item, make_registry()) == ["missing value"]

def test_origin_prefix():
    ...assert registry_problems(reg, origin=lambda k, i: "core/items.yaml: ")[0].startswith(
        "core/items.yaml: zap: ")
```

`status(id, applies)` is a tiny local helper in the test. The `...` lines build the entry
inline.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(engine): content validation shared by packs and GM-made content`

---

### Task 5: The pack format: manifest, parsing and layering

**Files:** create `packs/{__init__,manifest,files,parse,resolve}.py` and update
`tests/confinement.py` (the `yaml` row). Tests go in `test_packs.py`.

**Interfaces:**
- Consumes: Tasks 2 and 4.
- Produces:
  - **`PackManifest`** (frozen, `extra="forbid"`):
    - `schema_version: Literal[1]`
    - `id` matching `^[a-z0-9_-]+$`
    - `name`, `version: int ≥ 1`, `description = ""`
    - `extends: list[str] = []`
    - `remove: dict[str, list[str]] = {}`, keyed by content kind
    - `currency: str | None = None`
    - Task 9 adds `rewards`.
  - **`PackFiles(manifest: str, entries: Mapping[str, str], setting: str = "")`**
    (frozen): the YAML texts keyed by file name, plus the `setting.md` text.
  - **`pack_fingerprint(files) -> str`:** a sha256 over the manifest, then the sorted
    (name, text) entries, then the setting. Each part is length-prefixed.
  - **`PackError(Exception)`:** `.errors: list[str]`, and `str()` joins them with
    newlines.
  - **`ParsedPack(manifest, entries: list[tuple[ContentEntry, str]], setting: str)`:**
    each entry is paired with its file name.
  - **`parse_pack(files) -> ParsedPack`:** collects **every** problem, then raises
    `PackError`. Problems:
    - manifest YAML or field errors (as `pack.yml: …`)
    - per file: a YAML syntax error (`{file}: #0: YAML syntax error: …`), or not a list
    - per entry: not a mapping, a validation error with `loc: msg; …`, or a duplicate
      kind and id in the pack (`… (first defined in a.yaml)`)
    - `setting.md` longer than `SETTING_CAP = 6000` characters
  - **`PackRef(id, version)`**
  - **`ResolvedPack(registry, chain: list[PackRef], origins: dict[tuple[str,str], str], setting: str, currency: str)`:**
    origins are `"{pack_id}/{file}"`. `currency` defaults to `"gold"`, and the last pack
    in the chain that sets it wins. `setting` is the chain's settings, parents first,
    joined by a blank line.
  - **`resolve_pack(pack_id, available: Mapping[str, ParsedPack]) -> ResolvedPack`:**
    1. Ancestors merge depth-first, parents first, each **once**.
    2. A pack's `remove` drops inherited entries. Removing an id that wasn't inherited is
       an error.
    3. A pack's own entries then add to or replace inherited entries with the same kind
       and id.
    4. Finally `registry_problems(registry, origin=…)` runs.

    Errors:
    - a missing pack or parent: `pack 'x' extends unknown pack 'y'`
    - an extends cycle: `extends cycle: a -> b -> a`
    - any registry problem

    All errors are raised together as one `PackError`.

- [ ] **Step 1: Write the failing tests**

```python
def files(manifest: str, **entries: str) -> PackFiles: ...   # helper: PackFiles(manifest, entries)

BASE = "schema_version: 1\nid: base\nname: Base\nversion: 1\n"
# BASE_ENTRIES: YAML text holding guard, broken, slash (physical) and fire (magical): a minimal valid pack

def test_minimal_pack_resolves():
    r = resolve_pack("base", {"base": parse_pack(files(BASE, **{"core.yaml": BASE_ENTRIES}))})
    assert [p.id for p in r.chain] == ["base"] and r.currency == "gold"

def test_every_problem_is_reported_with_file_and_id():
    with pytest.raises(PackError) as e:
        parse_pack(files(BASE, **{"a.yaml": "- [unclosed", "b.yaml": "- {kind: skill, id: s}",
                                  "c.yaml": "{kind: skill}"}))
    errs = e.value.errors
    assert any(x.startswith("a.yaml: #0: YAML syntax error") for x in errs)
    assert any(x.startswith("b.yaml: s: attribute: Field required") for x in errs)
    assert any(x.startswith("c.yaml: #0: expected a list of entries") for x in errs)

def test_extends_remove_and_replace():
    # child extends base, removes skill 'old', replaces source 'fire' as physical
    r = resolve_pack("child", {"base": ..., "child": ...})
    assert [p.id for p in r.chain] == ["base", "child"]
    assert not r.registry.has("skill", "old")
    assert r.registry.get_source("fire").category == "physical"
    assert r.origins[("source", "fire")] == "child/over.yaml"

def test_diamond_merges_each_ancestor_once(): ...    # a extends b, c; both extend base → chain base, b, c, a

def test_extends_cycle_and_missing_parent():
    with pytest.raises(PackError, match="extends cycle: a -> b -> a"): resolve_pack("a", {...})
    with pytest.raises(PackError, match="pack 'a' extends unknown pack 'zz'"): resolve_pack("a", {...})

def test_removing_what_was_not_inherited_is_an_error(): ...

def test_fingerprint_changes_with_any_text():
    a = files(BASE, **{"x.yaml": "[]"})
    assert pack_fingerprint(a) != pack_fingerprint(files(BASE, **{"x.yaml": "[] "}))
```

The `...` bodies build the packs inline from small YAML strings that extend `BASE`.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes, including `test_architecture` with the new
`yaml` rule.

- [ ] **Step 3: Commit:** `feat(engine): versioned pack format with extends/remove layering`

---

### Task 6: The built-in packs (converter and server file reader)

**Files:**
- Create `tools/convert_infinityroll_pack.py`
- Create `packages/server/src/taleweaver_server/adapters/packs/{__init__,files}.py`
- Create `packages/server/src/taleweaver_server/builtin_packs/{warhammer_fantasy,witcher}/`
  (generated)
- Tests: `packages/server/tests/test_pack_files.py`, `tests/test_convert_pack.py` and
  `tests/test_builtin_packs.py`

**Interfaces:**
- Consumes: `PackFiles`, `parse_pack` and `resolve_pack` (Task 5).
- Produces:
  - **`adapters.packs.files.read_pack_dir(path: Path) -> PackFiles`:** reads
    `pack.yml`, every `*.yaml` (sorted) and an optional `setting.md`, all as UTF-8. It
    ignores every other file. A missing `pack.yml` raises `FileNotFoundError` naming it.
  - **`adapters.packs.files.BUILTIN_PACKS_DIR: Path`:** the `builtin_packs` folder.
  - **`tools/convert_infinityroll_pack.py SRC DEST`:**
    - `convert(src: Path, dest: Path) -> None` writes `DEST/pack.yml` as
      `schema_version: 1` followed by the source manifest's keys in order, and copies
      every `*.yaml` and `setting.md` byte for byte.
    - It opens **only** `pack.yml`, `*.yaml` and `setting.md`, never anything else in
      `SRC`.
    - It refuses (`SystemExit` with a message) when `DEST` exists and is not empty.
    - The `main()` CLI converts, then resolves the result with the engine, prints
      `ok: <id> (<n> entries)` or every problem, and exits 0 or 1.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_convert_pack.py
def test_convert_copies_only_pack_files(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    (src / "pack.yml").write_text("id: p\nname: P\nversion: 1\n")
    (src / "skills.yaml").write_text("- {kind: skill, id: s, attribute: wits}\n")
    (src / "setting.md").write_text("# P\n")
    (src / "config.yml").write_text("api_key: SECRET\n")     # must never be read or copied
    convert(src, tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["pack.yml", "setting.md", "skills.yaml"]
    assert (tmp_path / "out" / "pack.yml").read_text().startswith("schema_version: 1\nid: p\n")

def test_convert_refuses_non_empty_destination(tmp_path): ...
```

```python
# tests/test_builtin_packs.py
@pytest.mark.parametrize("pack_id", ["warhammer_fantasy", "witcher"])
def test_builtin_pack_resolves_cleanly(pack_id):
    files = read_pack_dir(BUILTIN_PACKS_DIR / pack_id)
    resolved = resolve_pack(pack_id, {pack_id: parse_pack(files)})
    assert len(resolved.registry) > 1000 if pack_id == "warhammer_fantasy" else 500
    assert resolved.registry.all_of(Archetype)
    assert resolved.setting

def test_warhammer_currency():
    ...assert resolved.currency == "gold crowns"
```

Write the threshold as an explicit `expected_min = {"warhammer_fantasy": 1000, "witcher": 500}`
dict. After converting, check the real entry counts and set the floors to about 90% of
them.

`packages/server/tests/test_pack_files.py` checks that `read_pack_dir` skips `notes.txt`
and `config.yml`, and that a missing `pack.yml` raises `FileNotFoundError`.

- [ ] **Step 2: Run the tests and check that they fail.**

- [ ] **Step 3: Implement `read_pack_dir` and the converter.**

- [ ] **Step 4: Convert both packs**

Run:
```bash
uv run python tools/convert_infinityroll_pack.py ~/Documents/projects/InfinityRoll/src/infinityroll/packs/warhammer_fantasy packages/server/src/taleweaver_server/builtin_packs/warhammer_fantasy
uv run python tools/convert_infinityroll_pack.py ~/Documents/projects/InfinityRoll/src/infinityroll/packs/witcher packages/server/src/taleweaver_server/builtin_packs/witcher
```
Expected: `ok: warhammer_fantasy (N entries)` and `ok: witcher (M entries)`. If the
engine reports problems, the engine disagrees with InfinityRoll's rules. Fix the
**engine** to match the reference, not the data, and ledger a ruling for each fix.

- [ ] **Step 5: Run the full suite and check that it passes**

Run: `uv run pytest -q`
Expected: PASS

- [ ] **Step 6: Commit**

`feat(packs): built-in Warhammer Fantasy and Witcher packs in the new format`

---

### Task 7: Character sheets and gear

**Files:** create `character.py` and `equipment.py`, with tests in `test_character.py`
and `test_equipment.py`.

**Interfaces:**
- Consumes: Tasks 1, 2 and 3.
- Produces:
  - **`CharacterSheet`** (frozen):
    - `id`, `name`, `level` ≥1 = 1, `xp` = 0, `attributes`
    - `skills: dict[str,int]`, `abilities: list[str]`, `known_abilities: list[str]`
    - `equipment: dict[Slot,str]`, `affinities: dict[str,Affinity]`
    - `attack: Attack|None`, `ai: AiStyle = default`, `creature_id: str|None`
    - `hp: int|None` and `mp: int|None`, where None means full
    - `attribute_points`, `skill_points`, `ability_picks`, all 0
    - `archetype: str|None`
  - **Constructors:**
    - `from_archetype(archetype, character_id, name) -> CharacterSheet` copies the
      attributes, skills, abilities (also as `known_abilities`), equipment and
      `archetype`.
    - `from_creature(creature, character_id, name=None) -> CharacterSheet` copies the
      level, attributes, abilities, affinities, attack, `ai` and `creature_id`.
  - **Derived values:**
    - `equipment_modifiers(sheet, registry) -> dict[str,int]`: worn items' modifiers
      summed. Unknown items add nothing.
    - `sheet_stats(sheet, registry) -> DerivedStats`
    - `effective_attribute(sheet, attr, modifiers) -> int`, never below 0
    - `current_hp_mp(sheet, stats) -> tuple[int,int]`
    - `weapon_attack(sheet, registry) -> Attack|None`: the main-hand weapon's attack,
      else the sheet's own, else None
    - `starting_inventory(archetypes) -> dict[str,int]`: counted, in first-seen order
  - **`equipment.py`:**
    - Types:
      - `WEARABLE = (main_hand, off_hand, armor, accessory)`
      - `EquipmentError`
      - `StatChange(label, before: str, after: str)`
      - `Equipped(sheet, displaced: str | None)`
      - `Used(sheet, hp_gained: int, mp_gained: int, text: str)`, where `text` is
        `"+20 HP"`, `"+5 MP"` or `"+20 HP, +5 MP"`
    - `can_equip(sheet, item) -> str | None` returns:
      - `"{item} can't be worn"` when the slot isn't wearable
      - `"needs level {n} ({name} is L{level})"` when the item's level is too high
      - None when it can be worn
    - `equip(sheet, item, registry) -> Equipped` and
      `unequip(sheet, slot, registry) -> Equipped` keep the HP and MP missing:
      new hp = new max − (old max − hp), where None stays None. A change that would
      leave HP < 1 or MP < 0 raises
      `EquipmentError("{name} is too hurt for that change of gear")`, or the "drained
      of MP" variant.
    - `stat_numbers(sheet, registry) -> dict[str,str]`: derived stats labelled as in
      InfinityRoll ("Max hp", …), each attribute title-cased, and `"Attack": "slash 6"`
      or `"—"`.
    - `preview(sheet, item, registry) -> list[StatChange]` and `preview_unequip(...)`
      list only the stats that change.
    - `usable_outside_combat(item) -> bool`: only heal and restore_resource effects.
    - `use_outside_combat(sheet, item, registry) -> Used`:
      - heals are capped at max HP
      - `"{item} can only be used in a fight"` when the item doesn't qualify
      - `"{name} is already at full health"` when nothing is gained, or `"MP"` for an
        MP item
      - a full result is stored back as None

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_from_archetype_copies_and_owns_its_lists`:** changing the archetype-derived
  list on the new sheet's copy doesn't affect the archetype. Use `model_copy` semantics.
- **`test_equip_keeps_hp_missing_and_returns_new_sheet`:** armor adding `max_hp` +10 on a
  sheet with 30/44 HP gives 40/54. The original sheet still reads 30, and its equipment
  is unchanged.
- **`test_equip_refuses_and_leaves_sheet_untouched`:** a −20 max_hp item at 15 HP raises
  `EquipmentError`, and the original is unchanged.
- **`test_can_equip_level_gate_and_unwearable`**
- **`test_preview_lists_only_changes`:** a sword changes only `"Attack"`.
- **`test_use_potion_caps_and_full_health_errors`:** heal 20 at 40/44 gives `"+4 HP"`
  with `hp is None`. Using it again raises `"... already at full health"`.
- **`test_bomb_is_fight_only`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(engine): immutable character sheets, gear and outside-combat use`

---

### Task 8: Progression and levelling

**Files:** create `progression.py` and `levelling.py`, with tests in
`test_progression.py` and `test_levelling.py`.

**Interfaces:**
- Consumes: Task 7.
- Produces:
  - **Constants:** `XP_PER_ENEMY_LEVEL = 25`, `MAX_ATTRIBUTE = 10`,
    `MAX_SKILL_RANK = 5`.
  - **`ProgressionError`**
  - **`xp_to_next(level) = 100·level`**
  - **`add_xp(sheet, amount) -> tuple[CharacterSheet, int]`:** the second value is the
    number of levels gained. Each level grants +2 attribute points, +2 skill points and
    +1 ability pick.
  - **Spending points:**
    - `spend_attribute_point(sheet, attr) -> CharacterSheet` raises `"no attribute points
      left"`, or `"{attr} is already at 10"`.
    - `spend_skill_point(sheet, skill_id, registry) -> CharacterSheet` raises `"unknown
      skill: 'x'"`, `"no skill points left"`, or `"{skill} is already at rank 5"`.
    - `learnable(sheet, registry) -> list[str]`: the class list up to the sheet's level
      in level order, then the taught `known_abilities`. Duplicates, already learned
      abilities, unknown ids and abilities above the sheet's level are dropped.
    - `learn_ability(sheet, ability_id, registry) -> CharacterSheet` raises `"no ability
      picks left"`, `"'x' is already learned"`, `"'x' requires a higher level"`, or
      `"'x' is not a known ability"`.
  - **`LevelPlan(raises: dict[str,int] = {}, ranks: dict[str,int] = {}, learn: list[str] = [])`**
    with `is_empty()`.
  - **`apply_plan(sheet, plan, registry) -> tuple[CharacterSheet, list[str]]`:**
    - It's all or nothing, because the input is never touched.
    - It keeps the HP and MP missing, clamped to hp ≥ 1 and mp ≥ 0.
    - The change lines are `"Might 4→6"`, `"melee_basic 2→3"` and `"learns Shield
      Bash"`.
  - **`spendable(sheet, registry) -> int`:** points, plus picks only while something is
    learnable.
  - **`auto_build(sheet, registry) -> CharacterSheet`:** InfinityRoll's spread.
    - Attribute points go two at a time across the first two attributes that aren't
      capped, highest first.
    - Skill points go the same way, ordered by (−rank, −attribute value, id).
    - Learnable abilities are taken up to the number of picks.
    - It never raises: on a `ProgressionError` it returns the input sheet.

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_add_xp_multi_level`:** 250 XP at L1 gives L2 with 150 XP left over, 2/2/1
  points, and 1 level gained. The original stays at L1.
- **`test_spend_limits`**
- **`test_learnable_order_and_filters`**
- **`test_apply_plan_is_atomic`:** a plan whose last ability is unknown raises, and the
  input is unchanged.
- **`test_apply_plan_keeps_missing_hp_when_might_rises`**
- **`test_auto_build_spends_everything_it_can`:** an L3 sheet ends with 0 attribute
  points and 0 skill points.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(engine): XP, levelling points and staged level-up plans`

---

### Task 9: Economy: prices, haggling and reward tiers

**Files:**
- Create `economy/{__init__,prices,haggle,rewards}.py`
- Modify `packs/manifest.py` (add `rewards`) and `packs/resolve.py`
  (`ResolvedPack.rewards`)
- Tests: `test_prices.py`, `test_haggle.py`, `test_rewards.py`, plus extra
  `test_packs.py` cases

**Interfaces:**
- Consumes: Tasks 1–8.
- Produces:
  - **`prices.py`:**
    - Constants: `COIN_PER_POINT = 10`, `CONSUMABLE_SHARE = 3`,
      `DEFAULT_CURRENCY = "gold"` (move it here from `resolve.py`).
    - `power_price(item, registry) -> int` is `round(cost·10)`, divided by 3 and rounded
      for consumables. **New:** InfinityRoll applied the third only to GM bounds.
    - `price_of(item, registry) -> int` is `item.value` if set, else `power_price`.
      There are **no overrides** (strict amounts, spec §18 #1).
    - `buy_price(price, haggle_pct) -> int` is `ceil(price·(100+pct)/100)`.
    - `sell_price(price, haggle_pct) -> int` is
      `min(price·(100−pct)//200, buy_price(price, pct))`.
    - `coin_drop(creature, dice) -> int`: within its `coins` range, else
      `level·d5 + level`.
  - **`haggle.py`:**
    - `HAGGLE_SKILL = "persuade"`
    - `HAGGLE_PCT`: critical −20, success −10, partial 0, fail +10
    - `Attitude` (StrEnum): devoted, friendly, neutral, unfriendly, hostile
    - `TIER_BY_ATTITUDE`: devoted and friendly EASY, neutral MODERATE, unfriendly HARD,
      hostile VERY_HARD
    - `haggle_bonus(sheet, skill) -> int` is the base attribute plus the rank.
    - `best_haggler(sheets, skill) -> CharacterSheet | None`: ties go to the first.
    - `HaggleResult(haggler_id: str, check: CheckResult, pct: int)`
    - `haggle(sheets, skill, attitude, dice) -> HaggleResult` raises `ValueError` when
      `sheets` is empty.
  - **`rewards.py` (new, spec §7):**
    - `RewardTier` (StrEnum): trivial, small, fair, large, hoard.
    - `RewardTables(coin: dict[RewardTier,int], xp: dict[RewardTier,int])`, frozen. Both
      tables must hold every tier.
    - `DEFAULT_REWARDS`:
      - coin per level: trivial 2, small 10, fair 30, large 80, hoard 250
      - XP per level: trivial 5, small 15, fair 40, large 80, hoard 150
    - `coin_amount(tier, level, dice, tables=DEFAULT_REWARDS) -> int` is
      `max(1, round(dice.variance(coin[tier]·level, 20)))`. It is used for rewards,
      fees and bribes alike.
    - `xp_amount(tier, level, tables=DEFAULT_REWARDS) -> int` is `xp[tier]·level`, with
      no dice.
    - `reward_item(tier, level, registry, dice, tables=DEFAULT_REWARDS) -> Item | None`:
      - Candidates are items with `level ≤ level`, `price_of > 0` and a price within
        [50%, 150%] of the target `coin[tier]·level`.
      - It picks with `dice.d(len)` in registry order.
      - With no candidates, it takes the affordable item (price ≤ 150% of target) with
        the highest price.
      - It returns None for an empty registry.
  - **`PackManifest.rewards: RewardTables | None = None`**
  - **`ResolvedPack.rewards: RewardTables`:** the last pack in the chain that sets it
    wins, else `DEFAULT_REWARDS`.

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_buy_and_sell_with_haggle`:**
  - price 100, pct −10: buy 90, sell 55
  - pct +10: buy 110, sell 45
  - price 1, pct −20: sell = `min(1·120//200, 1)` = 0
- **`test_price_of_prefers_value_then_power_with_consumable_third`**
- **`test_haggle_uses_best_talker_and_attitude_dc`:** a fixed d20 against a hostile
  merchant uses DC 20. The result names the best haggler.
- **`test_coin_amount_scales_with_level_within_variance`:** fair at L3 falls within
  [72, 108] for 100 rolls.
- **`test_xp_amount_is_deterministic`:** large at L2 gives 160.
- **`test_reward_item_band_and_fallback`**
- **`test_pack_can_override_rewards`:** a manifest `rewards:` block wins in the resolved
  pack, and a partial table is a `PackError`.
- **`test_builtin_economy_sanity`:** in `tests/test_builtin_packs.py`, a fair reward at
  L1 in `warhammer_fantasy` returns an item.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(engine): prices, haggling and level-scaled reward tiers`

---

## After this plan

Plan 2b (engine combat) follows. It covers the combatant and combat state, the timeline,
effect resolvers, statuses, actions and their handlers, the engine with legal actions
and break/weakness, the enemy policy, the shared fight runner, results with XP and loot,
the sim, the encounter rating, and golden fight replays. It uses InfinityRoll's
`rules/combat/`, `encounter.py` and `sim.py` as the reference.
