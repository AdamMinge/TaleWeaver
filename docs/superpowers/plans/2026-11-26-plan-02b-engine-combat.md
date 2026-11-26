# Plan 2b: Engine Combat — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add InfinityRoll's timeline combat to `taleweaver_engine`:
- the combatant and combat state, the speed timeline and statuses
- hit and damage, the effect resolvers, and the action handlers
- the engine itself, with legal actions, weakness and Broken
- the enemy policy and the shared fight runner
- results with XP, loot and coin
- the balance sim and the encounter rating

Fights are pinned in two ways:
- **parity fixtures** recorded from InfinityRoll's own engine
- **golden replays**

**Architecture:** This is milestone 2, second half (spec §16), built on Plan 2a.

Combat is the one place in the engine that holds **mutable runtime state**: `Combatant`
and `CombatState` are plain dataclasses that live only for one fight. Rules stay pure
everywhere else:
- sheets and content are never mutated
- a finished fight returns **new** sheets in `CombatResult`

Extension points mirror InfinityRoll's:
- one `@resolve.register` per effect type
- one `@perform.register` per action type, plus its line in `legal_actions`

**Tech Stack:** Python ≥3.12, pydantic 2 (already in use), pytest.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md` (§7 timeline combat,
§9 parity checklist "Combat").

**Reference:** InfinityRoll `src/infinityroll/rules/combat/*`, `rules/encounter.py`,
`rules/sim.py` and `tests/test_golden_rules.py`. Read `src/` and `tests/` only, **never
a `config.yml`**.

## Global Constraints

- **Fidelity:**
  - Formulas, constants, roll labels and **roll order** are InfinityRoll's.
  - Event kinds, texts and data keys are InfinityRoll's **verbatim**.
  - The parity fixture (Task 5) enforces this byte for byte. Statement order inside
    handlers is behaviour.
- **Location:** everything lives in `packages/engine/src/taleweaver_engine/combat/` plus
  `sim.py` and `encounter.py` at the engine root. `random` stays confined to `dice.py`.
- **Immutability:**
  - `Combatant.sheet` is never mutated.
  - `CombatResult.party` holds new sheets built with `model_copy(update={"hp": …, "mp": …})`.
  - `CombatEngine` copies the inventory it is given.
- **Content lookups** use `registry.get(Kind, id)` (Plan 2a has no per-kind getters).
  The sheet's AI field is `sheet.ai` (an `AiStyle`).
- **Errors:**
  - `IllegalActionError` for an action that isn't legal.
  - `RuntimeError` only for real invariant breaks: a loop overrun, a result before the
    end, or a policy with nobody to target.
- **Gates:** the full suite `uv run pytest -q` stays green, and every task's completion
  run is the full suite.
- **Commit messages** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A fight where every enemy is immune** to the party's damage, or a party with no
   legal damaging action, ends by `MAX_TURNS` with `run_combat` returning None, rather
   than looping forever (Task 4).
2. **Reviving a fallen ally:** a `revive` on a 0-HP ally brings them back with ≥1 HP on
   the timeline. A revive on a living ally does nothing. Fallen combatants never act or
   take status ticks (Tasks 2 and 3).
3. **An absorb affinity** heals instead of damaging, and never counts as a weakness hit
   (Task 2).
4. **Fleeing when the fight forbids it** (`can_flee=False`): Flee isn't a legal action,
   and an `escape` effect does nothing (Tasks 2 and 3).
5. **The engine never mutates the caller's sheets or inventory.** After a fight, the
   sheets passed in still read their old HP, and the inventory dict passed in is
   unchanged (Tasks 3 and 4).

---

## File Structure

```
packages/engine/src/taleweaver_engine/combat/
  __init__.py      re-exports CombatEngine, CombatResult, actions, run_combat, choose_action
  actions.py       AttackAction, AbilityAction, ItemAction, DefendAction, FleeAction, Action, IllegalActionError
  combatant.py     Side, Controller, ActiveStatus, Combatant, UNARMED, round_half_up
  state.py         CombatOutcome, CombatEvent, CombatState
  timeline.py      delay_ticks, initial_schedule, order_key, next_actor, schedule_after_action, push_back, preview
  statuses.py      add_status, remove_statuses, decrement_statuses, has_skip_turn
  resolve.py       CRIT_MULT, AFFINITY_MULT, HitResult, DamageResult, roll_hit, compute_damage, apply_damage
  apply.py         EffectContext, resolve (singledispatch), apply_effect, tick_statuses
  handlers.py      ATTACK_DELAY, DEFEND_DELAY, FLEE_DELAY, TurnContext, perform (singledispatch)
  engine.py        SKIP_DELAY, BREAK_PUSHBACK, MAX_LOOP, CombatEngine
  results.py       CombatResult, build_result
  policy.py        HEAL_THRESHOLD_PCT, choose_action
  runner.py        MAX_TURNS, Chooser, party_from_archetypes, foes_from_creatures, run_combat
packages/engine/src/taleweaver_engine/sim.py        SimReport, run_auto_fight, simulate
packages/engine/src/taleweaver_engine/encounter.py  RUNS, THRESHOLDS, Rating, label_for, rate
packages/engine/tests/combat/   test_timeline.py, test_statuses.py, test_resolve.py, test_apply.py,
                                test_engine.py, test_policy.py, test_runner.py, combat_helpers.py
packages/engine/tests/test_sim.py, test_encounter.py
tests/parity/generate_infinityroll_fixture.py   run under InfinityRoll's venv; writes the fixture
tests/parity/infinityroll_fights.txt            recorded logs (committed)
tests/test_combat_parity.py                     TaleWeaver renders the same fights → identical text
tests/golden/fights.txt, tests/test_golden_fights.py   TaleWeaver-only replays (incl. coins, random chooser)
```

`combat_helpers.py` sits on the pytest pythonpath: add `packages/engine/tests/combat`.
It provides:
- `engine_with(party, enemies, registry, *, seed=1, inventory=None, can_flee=True)`
- `fighter(id, **attrs)`, which builds a `CharacterSheet`
- `FixedDice(values)`, a `Dice` whose `d()` returns the queued values in order, then
  repeats the last one

---

### Task 1: Combat state: actions, combatant, timeline and statuses

**Files:** create `combat/{__init__,actions,combatant,state,timeline,statuses}.py`. Tests
go in `tests/combat/test_timeline.py`, `test_statuses.py` and `combat_helpers.py`.

**Interfaces (Produces):**
- **`actions.py`:** frozen dataclasses:
  - `AttackAction(target: str)`
  - `AbilityAction(ability: str, targets: tuple[str, ...])`
  - `ItemAction(item: str, targets: tuple[str, ...])`
  - `DefendAction()`
  - `FleeAction()`
  - `Action` is their union, and `IllegalActionError(Exception)`.
- **`combatant.py`:**
  - `Side = Literal["party","enemy"]`
  - `Controller = Literal["player","policy"]`
  - `UNARMED = Attack(source="blunt", power=2, scales_with=MIGHT)`
  - `round_half_up(x) -> int` is `int(x + 0.5)`
  - `@dataclass(slots=True) ActiveStatus(status: Status, duration: int, stacks: int = 1)`
  - **`@dataclass Combatant`:**
    - fields: `id`, `name`, `side`, `sheet`, `registry` (repr=False), `hp`, `mp`,
      `statuses` = [], `shield` = 0, `shield_turns` = 0, `next_turn_at` = 0,
      `cooldowns: dict[str,int]` = {}, `controller` = "policy"
    - `from_sheet(sheet, side, registry, controller)`: HP and MP from `current_hp_mp`
    - `modifiers()`: equipment, plus status modifiers × stacks for `intensity`
    - `stats()`, `attribute(attr)`, `alive` (hp > 0)
    - `affinity(source_id)`: defaults to NORMAL
    - `weapon_attack()`: falls back to `UNARMED`
    - `has_status(id)`
- **`state.py`:**
  - `CombatOutcome = Literal["victory","defeat","fled"]`
  - `@dataclass(frozen=True, slots=True) CombatEvent(kind: str, text: str, data: dict[str, Any])`.
    This is InfinityRoll's `LogEntry`, renamed.
  - **`@dataclass CombatState`:**
    - fields: `combatants`, `now` = 0, `log: list[CombatEvent]`,
      `inventory: dict[str,int]`, `can_flee` = True, `outcome: CombatOutcome | None`,
      `known_affinities: set[tuple[str,str]]`, `turns` = 0
    - methods: `by_id`, `allies_of(c, alive=True)`, `opponents_of(c, alive=True)`,
      `emit(kind, text, **data)`
- **`timeline.py`:**
  - `delay_ticks(delay, speed)` is `delay*100 // max(speed,1)`.
  - `initial_schedule(combatants, dice)` sets each combatant's next turn to
    `delay_ticks(100, speed) + d20("initiative")`, in list order.
  - `order_key(c, index)` is `(next_turn_at, −speed, 0 if party else 1, index)`.
  - `next_actor(combatants)`: the living combatant with the lowest key, or None.
  - `schedule_after_action(c, now, delay)` sets the next turn to
    `now + delay_ticks(delay, speed)`.
  - `push_back(c, delay, now)` sets the next turn to
    `max(now, next_turn_at + delay_ticks(delay, speed))`.
  - `preview(combatants, n) -> list[str]`: the next n actor ids, each stepping
    `delay_ticks(100, speed)`.
- **`statuses.py`:**
  - `add_status(state, target, status, duration)`:
    - A new status is appended.
    - On an existing status:
      - `refresh`: duration becomes the max of the two
      - `stack_duration`: the durations add
      - `intensity`: stacks go up to `max_stacks`, and the duration resets
    - It emits `status_applied` with the text "{name} is afflicted with {status}." for
      a negative status, or "{name} gains {status}." otherwise.
  - `remove_statuses(state, target, status_id)`: `all_negative` removes every negative
    status.
  - `decrement_statuses(state, c)`:
    - each duration drops by 1
    - at 0 it emits `status_expired` ("{status} wears off {name}.")
    - `shield_turns` drops by 1, and the shield clears when it reaches 0
  - `has_skip_turn(c) -> bool`

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_delay_ticks`:** `delay_ticks(100, 16) == 625` and `delay_ticks(60, 0) == 6000`.
- **`test_initial_schedule_uses_speed_and_initiative`:** with `FixedDice([5])`, a speed-16
  fighter gets 630.
- **`test_ties_break_by_speed_then_party_then_order`**
- **`test_push_back_never_before_now`**
- **`test_preview_steps_by_speed`**
- **`test_stacking_modes`:** refresh keeps the max, stack_duration adds, and intensity
  caps at max_stacks and resets the duration.
- **`test_intensity_multiplies_modifiers`**
- **`test_decrement_expires_and_clears_shield`:** checks the emitted event kinds and
  texts.
- **`test_remove_all_negative_keeps_positive`**
- **`test_from_sheet_reads_current_hp_mp`:** a sheet with `hp=None` starts full.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(combat): combatants, combat state, timeline and statuses`

---

### Task 2: Hit, damage and the effect resolvers

**Files:** create `combat/resolve.py` and `combat/apply.py`. Tests go in
`tests/combat/test_resolve.py` and `test_apply.py`.

**Interfaces:**
- Consumes: Task 1, plus Plan 2a's effects, `scaling_bonus` and `heal_amount`.
- Produces:
  - **Constants:** `CRIT_MULT = 1.5`, and `AFFINITY_MULT` with weak 1.5, normal 1.0,
    resist 0.5, immune 0.0.
  - **`roll_hit(dice, attacker, target, magical) -> HitResult(natural,total,evasion,hit,crit)`:**
    - It rolls `d20("hit")` + SPIRIT for magical attacks or AGILITY otherwise.
    - A natural 1 misses, a natural 20 hits and crits, and anything else hits when
      total ≥ evasion.
  - **`compute_damage(dice, attacker, target, *, power, source, scales_with, ignore_defense, crit=False, from_status=False) -> DamageResult(amount, affinity, shielded=0, healed=0)`:**
    1. base = power + `scaling_bonus(attacker.attribute(scales_with))` (only when
       `scales_with` is set and `from_status` is False)
    2. minus defense for physical damage, or resistance for magical, unless
       `ignore_defense`
    3. at least 1
    4. by affinity:
       - **absorb:** healed = max(1, round_half_up(variance(base)))
       - **immune:** 0
       - **otherwise:** max(1, round_half_up(variance(base × AFFINITY_MULT ×
         (1 + damage_taken_pct/100) × (1.5 if crit))))
  - **`apply_damage(target, result) -> DamageResult`:** absorb heals up to max HP.
    Otherwise the shield soaks first, and HP floors at 0.
  - **`@dataclass(slots=True) EffectContext`:** `dice`, `registry`, `state`, `user`,
    `target`, `crit` = False, `from_status` = False, `stacks` = 1,
    `weakness_hit` = False.
  - **`resolve`:** a singledispatch with one rule per effect type.
  - **`apply_effect(effect, ctx)`:** the target is the user for `on: self`. It skips
    fallen targets except for `revive`.
  - **The resolver rules:**
    - **damage:**
      - power = `power + power_per_stack·stacks`
      - non-normal affinities are recorded in `known_affinities` as
        `(creature_id or sheet.id, source)`
      - events: `damage`, `heal` (absorb), `weakness` (on weak and not from a status,
        which also sets `ctx.weakness_hit`), and `defeated` at 0 HP, which clears
        statuses and the shield
    - **heal:** `heal_amount(power, user attribute)`, capped at max HP. Event `heal`.
    - **apply_status:** `dice.percent(chance)`, then add it or emit `status_resisted`.
    - **remove_status**
    - **modify_stat:**
      - it becomes a synthetic refresh status `mod_{stat}_{up|down}`, named
        `"{stat} {amount:+d}"`
      - an existing one is replaced only by a larger |amount|, and its duration becomes
        the max
    - **shield:** shield = max(shield, amount + user scaling); `shield_turns` = duration.
    - **timeline_shift:** `push_back`.
    - **restore_resource:** MP, capped.
    - **revive:**
      - fallen targets only
      - hp = max(1, max_hp·pct//100)
      - next turn = now + `delay_ticks(100, speed)`
      - event `revived`
    - **escape:** only when `state.can_flee`. It sets the outcome to `fled` and emits
      "The party escapes!".
  - **`tick_statuses(state, dice, registry, c, when)`:**
    1. For each status whose tick equals `when`, apply its effects with
       `from_status=True` and the status's stacks.
    2. Stop if the bearer falls. Otherwise emit `status_tick`.
    3. Then, if still alive, apply each worn item's trigger whose event equals `when`.

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_every_effect_type_has_a_resolver`:** loops over `EFFECT_TYPES`.
- **`test_roll_hit_natural_one_and_twenty`**
- **`test_physical_vs_magical_mitigation`**
- **`test_minimum_one_damage`**
- **`test_affinity_multipliers_and_crit`:** uses a `Dice` whose `variance` returns its
  input unchanged.
- **`test_absorb_heals_and_is_not_a_weakness`:** Review Focus #3.
- **`test_shield_soaks_first`**
- **`test_defeat_clears_statuses_and_shield`**
- **`test_modify_stat_keeps_the_stronger`**
- **`test_revive_only_fallen_and_reschedules`:** Review Focus #2.
- **`test_escape_respects_can_flee`:** Review Focus #4.
- **`test_tick_damage_over_time_stops_when_bearer_falls`**
- **`test_status_ticks_never_scale_with_attributes`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(combat): hit rolls, damage formula and effect resolvers`

---

### Task 3: Action handlers and the engine

**Files:** create `combat/handlers.py` and `combat/engine.py`. Tests go in
`tests/combat/test_engine.py`.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - **Delays:** `ATTACK_DELAY = 100`, `DEFEND_DELAY = 60`, `FLEE_DELAY = 100`.
  - **`@dataclass(slots=True) TurnContext`:** `state`, `registry`, `dice`, `actor`,
    `weak_targets: list[Combatant]`.
  - **`perform(action, ctx) -> int`:** a singledispatch that returns the action's delay.
    - **attack:**
      1. emit `attack`
      2. roll to hit (magical when the source's category is magical)
      3. on a miss, emit `miss`
      4. on a hit, apply the weapon's damage with the crit
      5. then the main hand's `on_hit` triggers
      6. a weakness hit adds the target to `weak_targets`
      7. if the target is still alive, the `on_struck` triggers of every item it wears
         fire, with the user and target swapped
    - **ability:**
      1. pay MP and HP
      2. set the cooldown to `cooldown + 1`
      3. emit `ability`
      4. resolve the targets
    - **item:**
      1. decrement the inventory (removing the key at 0)
      2. emit `item`
      3. resolve the targets
    - **defend:** add `guard` for 1 turn.
    - **flee:**
      - DC = 10 + the highest living enemy's agility
      - roll `d20("flee")` + the actor's agility
      - succeed with `flee` and outcome `fled`, or emit `flee_failed`
  - **Resolving targets** (InfinityRoll's `_resolve`):
    - `random_enemy` rolls `d(len(opponents),"random_target")`.
    - The damage source's category decides magical; an action with no damage counts as
      magical.
    - An opposing target rolls to hit. A miss emits `miss`.
    - `on: self` effects resolve once at the end, only while the actor is alive, and
      only if some target was hit or no opponent was targeted at all.
  - **Engine constants:** `SKIP_DELAY = 100`, `BREAK_PUSHBACK = 30`, `MAX_LOOP = 10_000`.
  - **`CombatEngine(registry, dice, party, enemies, inventory=None, can_flee=True, party_controller="player")`:**
    - **Enemy ids:** `{sheet.id}#{n}`. When a kind (by `creature_id or id`) appears more
      than once, names get the suffixes " A", " B", and so on.
    - **Inventory:** copied from the one passed in.
    - **Start:** `initial_schedule` runs.
    - **Properties and queries:**
      - `state`, `is_over`
      - `preview(n=8)`
      - `abilities_of(actor)`: the sheet's abilities plus those granted by worn items,
        de-duplicated in order
    - **`legal_actions(actor)`:**
      - An attack on each living opponent.
      - Abilities that are affordable (mp ≥ cost and hp > hp cost), off cooldown, and
        have targets.
      - Items, for the party only: count > 0, has a `use`, and has targets.
      - `DefendAction`.
      - `FleeAction`, for the party when `can_flee`.
      - An empty list when the fight is over or the actor has fallen.
    - **`next_turn() -> Combatant | None`:**
      1. pick the next actor and set `now`
      2. tick cooldowns down to 0
      3. `turn_start` statuses tick; if the actor falls, check for the end and continue
      4. read the skip flag, then `decrement_statuses`
      5. a skip emits `skip` and reschedules with `SKIP_DELAY`
      6. otherwise return the actor

      It raises `RuntimeError` after `MAX_LOOP` iterations.
    - **`act(actor, action) -> list[CombatEvent]`:**
      1. `IllegalActionError` unless the action is in `legal_actions`
      2. `perform`
      3. if anyone was hit on a weakness, the delay is halved, and each distinct living
         target that isn't already Broken gets `broken` for 1 turn, is pushed back by
         `BREAK_PUSHBACK` and emits `broken`
      4. `turn_end` statuses tick if the actor is alive
      5. schedule the actor
      6. `turns += 1`
      7. check for the end: victory when no enemies live, defeat when no party members
         live, then emit `outcome` once
      8. return the new events
    - **`result() -> CombatResult`:** cached, and requires the fight to be over (Task 4).

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_enemy_ids_and_letters`:** two wolves and a goblin give `wolf#1 "Wolf A"`,
  `wolf#2 "Wolf B"` and `goblin#1 "Goblin"`.
- **`test_legal_actions_by_side`:** items and flee are for the party only, and flee
  disappears with `can_flee=False` (Review Focus #4).
- **`test_unaffordable_and_cooling_abilities_are_not_legal`**
- **`test_illegal_action_raises`**
- **`test_weakness_halves_delay_and_breaks_once`**
- **`test_drain_self_heal_only_when_landed`**
- **`test_skip_turn_status`**
- **`test_fallen_never_act`:** Review Focus #2.
- **`test_victory_defeat_and_outcome_event_once`**
- **`test_engine_copies_inventory_and_never_touches_sheets`:** Review Focus #5.
- **`test_flee_dc_uses_fastest_enemy`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(combat): action handlers and the timeline combat engine`

---

### Task 4: Results, enemy policy and the fight runner

**Files:** create `combat/results.py`, `combat/policy.py` and `combat/runner.py`, and
fill in `combat/__init__.py`. Tests go in `tests/combat/test_policy.py` and
`test_runner.py`.

**Interfaces:**
- Consumes: Task 3, plus Plan 2a's `coin_drop` and `XP_PER_ENEMY_LEVEL`.
- Produces:
  - **`@dataclass(frozen=True) CombatResult`:**
    - `outcome`
    - `xp: int`
    - `loot: tuple[str, ...]`
    - `coins: int`, which is **new**
    - `party: tuple[CharacterSheet, ...]`
    - `inventory: Mapping[str,int]`
    - `known_affinities: frozenset[tuple[str,str]]`
    - `turns: int`
  - **`build_result(state, registry, dice) -> CombatResult`:** it raises `RuntimeError`
    when the fight isn't over. On victory, for each enemy in order:
    - xp += 25 × level
    - each loot entry rolls `percent(chance,"loot")`

    **After all loot rolls**, each enemy that has a creature rolls `coin_drop`, in enemy
    order. This is new, and it happens after the loot so InfinityRoll's roll order is
    unchanged. Party sheets are copied with the combatant's HP and MP.
  - **`HEAL_THRESHOLD_PCT = 40`**
  - **`choose_action(engine, actor) -> Action`,** as in InfinityRoll:
    1. **Heal:** single-target abilities that heal without damaging. Pick the neediest
       ally below 40% HP, using their most costly heal.
    2. **Pick a target:**
       - `pack_hunter`: the opponent with the lowest HP
       - `brute`: the highest HP
       - otherwise `d(len,"ai_target")`
    3. **Weakness:** damaging abilities that include the target and have explicit
       targets, aimed at a weak affinity. Pick the most costly.
    4. **Otherwise:** `caster`, or `percent(50,"ai_ability")`, uses the most costly
       damaging ability.
    5. **Else** attack the target. It raises `RuntimeError` when there are no opponents.
  - **`MAX_TURNS = 1000`**
  - **`Chooser = Callable[[CombatEngine, Combatant], Action]`**
  - **`party_from_archetypes(registry, ids) -> list[CharacterSheet]`:** ids
    `f"{archetype}_{i}"`, named after the archetype.
  - **`foes_from_creatures(registry, ids) -> list[CharacterSheet]`**
  - **`run_combat(engine, choose, *, on_event=None, on_turn_start=None, max_turns=MAX_TURNS) -> CombatResult | None`:**
    - events are delivered in order after each `next_turn` and after each `act`
    - it returns None when `turns` reaches `max_turns`
    - exceptions from `choose` propagate

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_result_requires_end`**
- **`test_victory_xp_loot_then_coins_roll_order`:** a `FixedDice` sequence proves the
  loot rolls come before the coin rolls.
- **`test_result_sheets_are_new_and_callers_unchanged`:** Review Focus #5.
- **`test_policy_heals_neediest_ally`**
- **`test_pack_hunter_and_brute_targets`**
- **`test_policy_prefers_weakness`**
- **`test_caster_always_uses_damaging_ability`**
- **`test_run_combat_delivers_events_in_order`**
- **`test_immune_stalemate_times_out`:** `max_turns=50` returns None. This is Review
  Focus #1.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(combat): results with xp, loot and coin; enemy policy; fight runner`

---

### Task 5: Sim, encounter rating, InfinityRoll parity and golden replays

**Files:**
- Create `sim.py` and `encounter.py`.
- Create `tests/parity/generate_infinityroll_fixture.py`,
  `tests/parity/infinityroll_fights.txt`, `tests/test_combat_parity.py`,
  `tests/golden/fights.txt` and `tests/test_golden_fights.py`.
- Tests: `packages/engine/tests/test_sim.py` and `test_encounter.py`.

**Interfaces:**
- Consumes: Task 4, `BUILTIN_PACKS_DIR`, `read_pack_dir` and `load_pack`.
- Produces:
  - **`SimReport(runs, victories, defeats, fled, timeouts, avg_turns)`** with
    `victory_rate`.
  - **`run_auto_fight(registry, party_ids, enemy_ids, seed, max_turns=MAX_TURNS) -> CombatResult | None`:**
    policy on both sides, and no consumables.
  - **`simulate(registry, party_ids, enemy_ids, runs, seed) -> SimReport`:** run i uses
    `Dice(seed + i)`.
  - **`RUNS = 100`**, and `THRESHOLDS = ((0.9,"easy"),(0.6,"fair"),(0.3,"hard"))`, with
    anything lower being "deadly".
  - **`Rating(label, win_rate)`:** `str()` gives `"fair (72% win)"`.
  - **`label_for(win_rate)`**
  - **`rate(party, enemies, registry, inventory, seed, runs=RUNS) -> Rating`:** policy on
    both sides, with deep copies of nothing, since sheets are immutable. A timeout counts
    as a loss.
  - **The parity render format,** shared by both sides and taken from InfinityRoll's
    `tests/test_golden_rules.py::_render`:
    - one line per event: `kind|text|json(data, sort_keys)`
    - then `outcome=… xp=… loot=[…] turns=…`
    - then `"{id} {hp}/{mp}"` for each party member
    - then `inventory=[…]`, with the items sorted
    - then `known_affinities=[…]`, sorted

    Loot renders as a list. Coins are **not** rendered.
  - **The parity scenarios,** using the `warhammer_fantasy` pack:
    - 2 parties:
      - (a) the first four archetypes in registry order
      - (b) the first archetype alone
    - × 3 enemy groups:
      - `[wolf, wolf, goblin]`
      - the first three creatures of level 1 in registry order
      - one creature of level 3
    - × seeds 1–4
    - × 2 choosers: the policy, and InfinityRoll's random chooser
      (`Dice(seed + 1000)` picks among legal actions)

    Each scenario uses inventory `{"potion": 3}` (if the pack has `potion`, else empty),
    `can_flee=True`, `party_controller="policy"` and max 400 turns. The generator writes
    the scenario header line before each block, so both sides list the same scenarios.

- [ ] **Step 1: Generate the parity fixture from InfinityRoll**

`tests/parity/generate_infinityroll_fixture.py OUT` imports `infinityroll` and loads
InfinityRoll's own `warhammer_fantasy` pack. The pack content is the same data as our
converted pack. It renders every scenario. Run it in InfinityRoll's environment without
changing its lock:

```bash
uv run --project ~/Documents/projects/InfinityRoll --frozen python tests/parity/generate_infinityroll_fixture.py tests/parity/infinityroll_fights.txt
```

Expected: the file is written, with about 96 scenario blocks.

Exclude this generator from mypy and pytest collection, since its name doesn't start with
`test_`. It is the only file allowed to import `infinityroll`. If InfinityRoll's
environment can't run, stop and ledger it. Do **not** hand-write the fixture.

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_combat_parity.py
def test_fights_match_infinityroll_roll_for_roll():
    expected = PARITY.read_text().split(SEP)
    actual = [render_scenario(s) for s in scenarios(load_warhammer())]
    for want, got in zip(expected, actual, strict=True):
        assert got == want            # first differing scenario shows a readable diff
```

`tests/test_golden_fights.py` renders the same scenarios, plus coins, with TaleWeaver's
engine into `tests/golden/fights.txt`. `UPDATE_GOLDEN=1` rewrites the file. The test then
asserts the file is unchanged.

`test_sim.py` and `test_encounter.py` cover:
- the sim's counts add up to `runs`
- a deterministic report for a fixed seed
- `label_for` at each threshold edge
- a hopeless fight rated `"deadly"`, and a trivial one rated `"easy"`

- [ ] **Step 3: Run the tests and check that they fail.**

- [ ] **Step 4: Implement `sim.py`, `encounter.py` and the shared render/scenario helpers.**

Put the helpers in `tests/parity/scenarios.py`, importable by both test files.

- [ ] **Step 5: Run the full suite and check that it passes**

Run: `UPDATE_GOLDEN=1 uv run pytest tests/test_golden_fights.py -q`, then
`uv run pytest -q`.
Expected: PASS. If the parity test fails, the first differing line shows where roll order
or text diverges. Fix the **engine**, never the fixture.

- [ ] **Step 6: Commit:** `feat(engine): fight sim, encounter rating, InfinityRoll parity and golden replays`

---

## After this plan

The engine has every rule InfinityRoll had. Plan 3 (persistence) is next: the Postgres
schema and migrations, repositories and the unit of work, pack storage and versioning,
and game creation with a frozen content snapshot.
