# Plan 5b: The Turn — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The game master plays. A player's action goes through four stages:

1. **Decide:** the main model, with read-only lookups, returns a typed `TurnPlan`.
2. **Resolve:** the rules engine applies the plan with the game's seeded dice. There is one
   repair round, and at most one follow-up round.
3. **Narrate:** prose streamed live to the client.
4. **Record:** everything is stored in one transaction.

A new game opens with a generated first scene. `/retry` retells the last turn in new
words. The terminal client shows narration as it is written.

**Architecture:** This is Plan 5b of three (5a was the plumbing; 5c is memory, recap and
the OpenAI adapter).
- **Plan data in the domain:** the plan, its operations and the results are frozen pydantic
  models in `domain/plan.py`. Entities and turn records live in `domain/world.py`, next to
  their repositories.
- **The turn in the application:** the turn lives in `application/brain/`.
  - `TurnState` is a mutable working copy of one game for one turn.
  - `resolve.py` holds one resolver per operation type, registered by type, as the engine
    does with effects.
  - `context.py` builds the prompts.
  - `roles.py` defines the model roles.
  - `narration.py` parses the narrator's markup.
  - `game_master.py` is the coordinator: opening, turn and retell.
- **The connection:** `entrypoints/api/play.py` passes each turn a sink that sends to
  whichever socket is attached to the game at the time. A turn therefore survives a
  dropped or taken-over connection.

**Tech Stack:** pydantic 2, SQLAlchemy Core and Alembic, FastAPI WebSockets, Textual 8.
All on the 5a `LLMClient` port. Tests use `ScriptedLLM`; no real model is called.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §7: tiers
- §8.1: the turn pipeline
- §8.2: the opening
- §8.3: context
- §8.4: limits
- §9: exploration parity
- §10: entities and turns
- §11: `NarrationChunk`
- §12: reconnect replaces streaming narration
- §17: what's left to the builder
- §18 #1 and #2

## Global Constraints

- **Layers and wiring:**
  - Server layers are `domain ← application ← adapters ← entrypoints`.
  - `tests/confinement.py` RULES are unchanged.
  - New collaborators are wired only in `entrypoints/wiring.py`.
- **Reply schemas:** reply models go through `strict_json_schema`.
  - Every field is required, so optional fields are nullable and have no defaults.
  - No numeric or length constraints go on reply fields. Resolve checks ranges, so one bad
    number is a repairable error, not a failed call.
- **Amounts:** the model never names coin, XP or prices. It picks a `RewardTier`
  (`trivial`, `small`, `fair`, `large`, `hoard`), and the engine sets the amount (§7, §18
  #1).
- **Planning rounds:**
  - At most two planning rounds per turn. A follow-up plan's own `follow_up` is ignored.
  - At most one repair round per planning round. Operations still invalid after repair are
    dropped, and the narrator is told (§8.1).
- **Narration:** the narrator never changes outcomes. It gets the settled results (§8.1).
- **Record:**
  - The plan, results, narration, state changes and story blocks commit in one unit of work
    under `lock_game` (§8.1, §10).
  - Any exception rolls the whole turn back, and the game is unchanged.
  - Money spent is still recorded, because `MeteredLLM` writes usage in its own unit of
    work.
- **Spending:** spend is checked before any model call of a turn, an opening or a retell
  (§8.4).
- **Secrets:** entities with `secret=True` appear only in the GM's context, marked
  `[secret]`. They never appear in story blocks or other player-facing text until revealed
  (§8.3, §9).
- **Player-facing errors:** use `LLMError.player_message` or fixed sentences. Model output,
  exception text and keys are never sent to the client or logged with secrets.
- **Tests:** never call a real model. Use `ScriptedLLM`. The one opt-in `live` test sends
  the `TurnPlan` schema to Haiku.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Bad ids, reused ids and gates on missing checks.** A model plan that names unknown
   ids, reuses an id, or gates on a missing or later check is repaired once. Whatever is
   still invalid is dropped and reported to the narrator. The turn never crashes.
2. **Narration that fails part-way.** If the stream breaks or refuses after chunks were
   shown, the whole turn rolls back, and the player sees the error where the live text
   was. The spend is recorded, and the player can send the action again.
3. **A dropped or taken-over connection mid-turn.** The turn still commits, and the
   connection that is open afterwards gets the turn's blocks exactly once.
4. **Secret entities.** They never produce a story line: no "New quest: …" for a secret
   quest, and no mention in change lines.
5. **The spend limit.** When it's reached, no model is called and the game is unchanged.
   The player is told when the limit resets, and the opening waits too.

---

## File Structure

| File | Responsibility |
|---|---|
| `server/domain/plan.py` (new) | `Gate`, the operation models, `Operation`, `TurnPlan`, `OpResult`, `TurnRecord`, `DC_TIERS` |
| `server/domain/world.py` (new) | `EntityKind`, `EntityStatus`, `Entity`, `ENTITY_ID` (imports nothing from `plan.py`, which imports it) |
| `server/domain/ports.py` | adds `EntityRepository`, `TurnRepository`, `PartyRepository.remove`, and `UnitOfWork.entities` / `.turns` |
| `server/application/schema.py` | drops pydantic's `discriminator` annotation |
| `server/adapters/db/tables.py`, `migrations/versions/0006_world.py`, `repositories.py`, `unit_of_work.py`, `engine.py` | storage and pool size |
| `server/application/brain/__init__.py` (new) | empty package |
| `server/application/brain/state.py` (new) | `TurnState`: load, copy and the dirty tracking Record needs |
| `server/application/brain/resolve.py` (new) | resolvers, `resolve()`, `Resolution`, `OpRejected` |
| `server/application/brain/context.py` (new) | `ContextBuilder`, budgets and the system blocks |
| `server/application/brain/prompts.py` (new) | the prompt texts (rules, decide, opening, narrate) |
| `server/application/brain/lookups.py` (new) | `find_content`, `look_up_entity` as `LookupTool`s |
| `server/application/brain/roles.py` (new) | `Role`, `DECIDE`, `OPENING`, `NARRATE` |
| `server/application/brain/narration.py` (new) | `parse_narration`, `LiveFilter` |
| `server/application/brain/game_master.py` (new) | `GameMaster` (opening, take_turn and retell), `TurnSink` |
| `server/application/play.py`, `views.py` | the backlog reads under the game lock, `/retry` in help |
| `server/entrypoints/wiring.py`, `api/play.py`, `api/sessions.py`, `api/app.py` | the sink, error mapping, the opening on connect, `/retry` |
| `protocol/play.py`, `version.py`, `__init__.py` | `NarrationChunk`, version `1.1` |
| `client/ui/play.py` | the live narration area, busy state, clearing on commit or error |
| tests | `schema_helpers.py`, `brain_builders.py`, `test_plan.py`, `test_world_repos` (in the contract file), `test_resolve.py`, `test_context.py`, `test_narration.py`, `test_game_master.py`, `test_play_ws.py`, client `test_play_screen.py`, `tests/test_client_server.py` |

---

### Task 1: The plan, its operations and their results

**Files:**
- Create: `packages/server/src/taleweaver_server/domain/plan.py`
- Modify: `packages/server/src/taleweaver_server/application/schema.py`
- Create: `packages/server/tests/schema_helpers.py`. Move `ALLOWED_KEYS` and
  `schema_nodes` there from `test_llm_port.py`, which then imports them.
- Test: `packages/server/tests/test_plan.py`
- Test: `packages/server/tests/test_live_anthropic.py` (one new `live` test)

**Interfaces:**
- Consumes:
  - `strict_json_schema` (5a)
  - engine `Attribute`, `Outcome`, `RewardTier` and `Attitude`
    (`taleweaver_engine.economy.haggle`)
- Produces, in `domain/plan.py`:
  - `class _Strict(BaseModel)`: frozen, `extra="forbid"`.
  - `DC = Literal["easy", "moderate", "hard", "very_hard", "heroic"]` and
    `DC_TIERS: dict[str, DCTier]`.
  - `class Gate(_Strict)`: `check: str` (the label of an earlier `Check` or
    `OpposedCheck` in the same plan) and `outcomes: list[Outcome]`.
  - The operations. Each has `op: Literal[...]` and `when: Gate | None`. Every other field
    is required:

    | Class | `op` | Fields |
    |---|---|---|
    | `Check` | `check` | `label: str`, `who: str` (a party member id), `attribute: Attribute`, `skill: str \| None`, `dc: DC`, `reason: str` |
    | `OpposedCheck` | `opposed_check` | `label`, `who`, `attribute`, `skill`, `against: str` (an entity id), `their_attribute: Attribute`, `their_skill: str \| None`, `reason` |
    | `GiveItem` | `give_item` | `item: str`, `count: int` |
    | `TakeItem` | `take_item` | `item`, `count` |
    | `GiveCoin` | `give_coin` | `size: RewardTier`, `reason: str` |
    | `TakeCoin` | `take_coin` | `size`, `reason` (fees, bribes) |
    | `AwardXp` | `award_xp` | `size`, `reason` |
    | `GiveRewardItem` | `give_reward_item` | `size` |
    | `CreateEntity` | `create_entity` | `id: str`, `kind: EntityKind`, `name: str`, `summary: str`, `secret: bool`, `attitude: Attitude \| None`, `place: str \| None`, `template: str \| None` (an archetype or creature id: the person gets a sheet) |
    | `UpdateEntity` | `update_entity` | `id`, `summary: str \| None`, `status: EntityStatus \| None`, `place: str \| None` |
    | `ChangeAttitude` | `change_attitude` | `id`, `attitude: Attitude` |
    | `Reveal` | `reveal` | `id` |
    | `MoveParty` | `move_party` | `place: str` |
    | `PassTime` | `pass_time` | `hours: int` |
    | `Rest` | `rest` | `hours: int` |
    | `AddCompanion` | `add_companion` | `id` (a person entity with a sheet) |
    | `RemoveCompanion` | `remove_companion` | `id` |
    | `TeachAbility` | `teach_ability` | `who`, `ability: str` |

    `EntityKind` and `EntityStatus` come from `domain/world.py`. Create that module in this
    task with just those two enums, and Task 2 adds `Entity`. The dependency runs one way,
    `plan.py → world.py`, so `TurnRecord` lives here in `plan.py`.
  - `Operation = Annotated[Check | OpposedCheck | … | TeachAbility, Field(discriminator="op")]`
  - `class TurnPlan(_Strict)`: `interpretation: str`, `operations: list[Operation]`,
    `narration_notes: str`, `follow_up: bool`.
  - `class TurnRecord` (frozen; added in Task 2, with its repository):
    - `game_id: UUID`
    - `number: int` (0 is the opening)
    - `kind: Literal["opening", "action"]`
    - `player_input: str`
    - `plans: tuple[TurnPlan, ...]`
    - `results: tuple[OpResult, ...]`
    - `narration: str`: the latest telling; `/retry` replaces it
    - `created_at: datetime`
  - `class OpResult(_Strict)`:
    - `round: int` (1 or 2) and `index: int` (its position in that round's plan)
    - `op: str`
    - `status: Literal["applied", "skipped", "dropped"]`
    - `summary: str`: what happened, written for the narrator
    - `outcome: Outcome | None`, for checks only
    - `error: str | None`
    - Defaults are allowed on this model, because it is never a reply schema.

- [ ] **Step 1: Write the failing tests** in `test_plan.py`:
  - `test_turn_plan_schema_is_strict_and_supported`:
    - `schema = strict_json_schema(TurnPlan)`.
    - Every node from `schema_nodes(schema)` has keys within `ALLOWED_KEYS`.
    - No node's `description` contains `"discriminator"`.
    - Every object has `additionalProperties is False` and `required == list(properties)`.
  - `test_every_operation_is_in_the_union`:
    - The `op` literals parsed from `TurnPlan.model_json_schema()` equal the set of the 18
      `op` values in the table above.
  - `test_plan_round_trips_with_gates`:
    - A plan with `Check(label="talk", …)` followed by
      `GiveItem(item="potion", count=1, when=Gate(check="talk", outcomes=["success", "critical"]))`.
    - It equals itself after `TurnPlan.model_validate_json(plan.model_dump_json())`.
  - Live, in `test_live_anthropic.py`:
    - `test_live_turn_plan_schema_is_accepted`, marked `live`.
    - `AnthropicLLM` with `claude-haiku-5-5`, effort `low`, `max_tokens=2000`.
    - Prompt: "Plan nothing: the player waits." Schema: `TurnPlan`.
    - Assert `isinstance(result.value, TurnPlan)`.
    - This proves the API compiles the schema.

- [ ] **Step 2: Run them.**
  Run: `uv run pytest -q packages/server/tests/test_plan.py`
  Expected: FAIL (`ModuleNotFoundError: taleweaver_server.domain.plan`).

- [ ] **Step 3: Implement `domain/plan.py`, and in `schema.py` drop `discriminator`.**
  Pop it in `_strict` before the leftover check, because providers don't read it. Add a
  case to `test_strict_schema_moves_unsupported_constraints_into_descriptions` asserting
  it's gone.

- [ ] **Step 4: Run** `uv run pytest -q packages/server/tests/test_plan.py packages/server/tests/test_llm_port.py`.
  Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): the turn plan, its operations and results"`

---

### Task 2: World storage — entities and turn records

**Files:**
- Modify: `packages/server/src/taleweaver_server/domain/world.py` (`Entity`, `ENTITY_ID`)
  and `domain/plan.py` (`TurnRecord`)
- Modify: `packages/server/src/taleweaver_server/domain/ports.py`
- Modify: `packages/server/src/taleweaver_server/adapters/db/tables.py`, `repositories.py`
  and `unit_of_work.py`
- Create: `packages/server/src/taleweaver_server/adapters/db/migrations/versions/0006_world.py`
- Modify: `packages/server/tests/fakes.py` (`MemoryEntities`, `MemoryTurns`,
  `MemoryParty.remove`, and the FLAT/NESTED families) and `db_helpers.py`
  (`CORE_TABLES`).
- Modify: `packages/server/tests/test_schema.py` (the table set)
- Test: `packages/server/tests/test_repository_contract.py`

**Interfaces:**
- Produces, in `domain/world.py`:
  - `ENTITY_ID = r"^[a-z0-9][a-z0-9-]{0,39}$"`
  - `class EntityKind(StrEnum)`: `person`, `place`, `faction`, `thread`, `quest`
  - `class EntityStatus(StrEnum)`: `active`, `resolved`, `failed`, `gone`
  - `class Entity` (frozen; `extra="forbid"`):

    | Field | Type | Default |
    |---|---|---|
    | `game_id` | `UUID` | |
    | `id` | `str` | |
    | `kind` | `EntityKind` | |
    | `name` | `str` | |
    | `summary` | `str` | |
    | `secret` | `bool` | `False` |
    | `status` | `EntityStatus` | `ACTIVE` |
    | `attitude` | `Attitude \| None` | `None` |
    | `place_id` | `str \| None` | `None` |
    | `sheet` | `CharacterSheet \| None` | `None` |
    | `created_turn` | `int` | |
    | `updated_turn` | `int` | |

  - `TurnRecord` itself goes in `domain/plan.py` (see Task 1's Interfaces).
- Produces, in `ports.py`:
  - `EntityRepository`:
    - `get(game_id, id) -> Entity | None`
    - `put(entity) -> None`: insert or replace
    - `list(game_id, *, kinds: Collection[EntityKind] | None = None, status: EntityStatus | None = None) -> list[Entity]`,
      ordered by `created_turn`, then `id`
  - `TurnRepository`:
    - `add(turn) -> None`
    - `last(game_id) -> TurnRecord | None`
    - `recent(game_id, n) -> list[TurnRecord]`: the last `n`, oldest first
    - `set_narration(game_id, number, narration) -> None`
  - `PartyRepository.remove(game_id, character_id) -> None`. Removing the hero raises
    `DomainError`.
  - `UnitOfWork.entities` and `UnitOfWork.turns`
- Tables:
  - `entities`:
    - Primary key `(game_id, id)`. `game_id` has a foreign key to `games` with
      `ondelete CASCADE`.
    - `kind`, `name`, `summary` and `status` are text. `secret` is a boolean.
    - `attitude` and `place_id` are nullable text.
    - `sheet` is nullable JSONB.
    - `created_turn` and `updated_turn` are integers.
    - Index `ix_entities_game_kind` on `(game_id, kind)`.
  - `turns`:
    - Primary key `(game_id, number)`, with the same foreign key.
    - `kind` text, `player_input` text, `plans` JSONB, `results` JSONB, `narration` text,
      `created_at` timestamptz.
  - Migration `0006_world`. Its downgrade drops both tables only when they are empty, and
    otherwise raises: downgrades never drop data casually.

- [ ] **Step 1: Write the failing contract tests.** They run on memory and SQL through the
  `uow_factory` fixture:
  - `test_entities_put_get_list_and_replace`:
    - Put a place, a secret quest and a person with a `soldier` sheet.
    - `list(kinds={PERSON})` returns only the person.
    - Putting the person again with a new summary replaces it.
    - The sheet survives a round trip, and so does an attitude of `friendly`.
  - `test_entities_are_per_game`: the same id in two games stays two rows.
  - `test_turns_add_last_recent_and_set_narration`:
    - Add turns 0, 1 and 2.
    - `last` is turn 2.
    - `recent(…, 2)` returns `[1, 2]`.
    - `set_narration(…, 1, "again")` shows on reload.
    - Plans and results round-trip, including a `Gate`.
  - `test_party_remove_companion_not_hero`:
    - Add a companion, then remove it, and `members` no longer has it.
    - Removing `"hero"` raises `DomainError`.
  - In `test_schema.py`, the table set includes `entities` and `turns`.

- [ ] **Step 2: Run them.**
  Run: `uv run pytest -q packages/server/tests/test_repository_contract.py -k "entities or turns or remove"`
  Expected: FAIL (`AttributeError: … 'entities'`).

- [ ] **Step 3: Implement** the domain, ports, tables, migration, SQL repositories (`SqlEntities`,
  `SqlTurns`, `SqlParty.remove`) and memory fakes. Fakes follow the per-key merge on commit.

- [ ] **Step 4: Run the whole gate:** `uv run pytest -q`.
  Expected: PASS, including Docker and migration tests.

- [ ] **Step 5: Commit**
  `git commit -m "feat(world): entities and turn records with migration 0006"`

---

### Task 3: Resolve — applying a plan with the engine

**Files:**
- Create: `packages/server/src/taleweaver_server/application/brain/__init__.py`, `state.py`
  and `resolve.py`
- Create: `packages/server/tests/brain_builders.py`.
  `turn_state(**overrides) -> TurnState` returns the base test pack's registry, with:
  - hero Mira, a `soldier` sheet, id `"hero"`
  - an inventory of `{"potion": 2}`
  - coins 50
  - a place entity `"wendt"`, where the party is
  - a person entity `"haske"` with a `scout` sheet and attitude `neutral`
  - `Dice(7)`
  - turn number 1
- Test: `packages/server/tests/test_resolve.py`

**Interfaces:**
- Consumes:
  - Task 1's operations and `OpResult`
  - Task 2's `Entity`
  - engine functions: `resolve_check`, `resolve_opposed`, `effective_attribute`,
    `equipment_modifiers`, `coin_amount`, `xp_amount`, `reward_item`, `add_xp`,
    `from_archetype` and `from_creature`
- Produces, in `state.py`:
  - `@dataclass class TurnState` with fields:
    - `game: Game`, `state: GameState`, `registry: Registry`
    - `party: dict[str, CharacterSheet]`: in party order, hero first
    - `inventory: dict[str, int]`, `entities: dict[str, Entity]`
    - `dice: Dice`
    - `number: int`: this turn's number
  - Its methods:
    - `async load(uow, game_id, number) -> TurnState` (classmethod)
    - `copy() -> TurnState`: dicts copied, and the dice restored from a snapshot, so a
      repaired plan rolls the same dice the rejected one would have
    - `party_level() -> int`: the highest member level
    - `changes(since: TurnState) -> WorldChanges`
  - `@dataclass(frozen=True) class WorldChanges`:
    - `sheets: list[CharacterSheet]`: saved members, joiners included
    - `joined: list[str]`
    - `left: list[str]`
    - `inventory: dict[str, int]`: deltas per item, never zero
    - `entities: list[Entity]`: new or changed
    - `state: GameState`: dice snapshot, clock, location, coins and `turn = number`
- Produces, in `resolve.py`:
  - `class OpRejected(Exception)`: its message is a short sentence for the repair round
    and the narrator.
  - `resolves(op_type)`: a decorator that registers `(op, TurnState) -> Applied`.
  - `@dataclass(frozen=True) class Applied`:
    - `summary: str`
    - `lines: tuple[NewBlock, ...]`: player-facing roll and change lines
    - `outcome: Outcome | None`
  - `@dataclass(frozen=True) class Resolution`:
    - `results: tuple[OpResult, ...]`
    - `lines: tuple[NewBlock, ...]`
    - `errors: tuple[str, ...]`: `"op {index} ({op}): {message}"` for each dropped op
    - `outcomes: dict[str, Outcome]`
  - `resolve(plan: TurnPlan, state: TurnState, round: int, *, outcomes: Mapping[str, Outcome] = {}) -> Resolution`
    - It mutates `state` and checks every op before changing anything, so a rejected op
      changes nothing.
    - `outcomes` carries round 1's check outcomes into round 2's gates.
- Rules each resolver enforces. A breach raises `OpRejected`, and the quoted messages are
  exact:

  | Op | Rule | Line(s) |
  |---|---|---|
  | `when` gate (all ops) | the check label must already be resolved (this or an earlier round); otherwise `"gate on unknown check '{label}'"`. If its outcome is not listed, the op is `skipped`, not dropped. | — |
  | `Check` | `who` in party; `skill` (if any) a known `Skill`; label unique in the plan (`"duplicate check label '{label}'"`); `dc` via `DC_TIERS` | roll: `"{name} — {Skill or Attribute name} {total} vs {dc}: {outcome}"` |
  | `OpposedCheck` | as `Check`; `against` an entity with a sheet (`"'{id}' has no sheet to roll with"`). The outcome is `success` when the attacker wins, else `fail`. | roll: `"{name} {a} vs {their name} {d}: {name or their name} wins"` |
  | `GiveItem` / `TakeItem` | a known `Item`; `1 <= count <= 20`; take needs the count (`"the party has only {n} {item}"`) | change: `"+{count} {Item name}"` / `"−{count} {Item name}"` |
  | `GiveCoin` / `TakeCoin` | amount `coin_amount(size, party_level, dice, game.rewards)`; take needs it (`"the party can't pay {amount} (has {coins})"`) | change: `"+{amount} {currency}"` / `"−{amount} {currency}"` |
  | `AwardXp` | `xp_amount(size, party_level, game.rewards)` to every member with `hp != 0` | change: `"+{xp} XP"`, plus `"{name} reaches level {level}"` per level-up |
  | `GiveRewardItem` | `reward_item(...)`; `None` → `"no item fits that reward"` | change: `"+1 {Item name}"` |
  | `CreateEntity` | `id` matches `ENTITY_ID` and is free (`"id '{id}' is taken"`); `place`, if set, is a place entity; `attitude` and `template` only for people; the template is an `Archetype` (`from_archetype`) or a `Creature` (`from_creature`), with sheet id = entity id | change, for a quest or thread that is not secret: `"New quest: {name}"` / `"Lead: {name}"` |
  | `UpdateEntity` | exists; `place` as above | change, for a quest or thread that is not secret, on status `resolved` or `failed`: `"Quest completed: {name}"` / `"Quest failed: {name}"` |
  | `ChangeAttitude` | a person | — |
  | `Reveal` | exists and is secret; sets `secret=False` | change for a quest or thread, as with `CreateEntity` |
  | `MoveParty` | a place entity; sets `state.location_id` | change: `"Now at: {name}"` |
  | `PassTime` | `1 <= hours <= 72`; adds to `GameClock` (day rolls over at 24) | — |
  | `Rest` | `1 <= hours <= 24`; every member's `hp` and `mp` set to `None` (full), then the time passes | change: `"The party rests and recovers."` |
  | `AddCompanion` | a person with a sheet, not already in the party; party size below `MAX_PARTY = 4` | change: `"{name} joins the party"` |
  | `RemoveCompanion` | in the party, not `"hero"` | change: `"{name} leaves the party"` |
  | `TeachAbility` | `who` in the party; a known `Ability`, not already in `known_abilities` | change: `"{name} can now learn {Ability name}"` |

  Changed entities get `updated_turn = number`. `summary` texts may include secret names,
  because they are for the narrator. `lines` never include them.

- [ ] **Step 1: Write the failing tests** in `test_resolve.py`, each built with `turn_state()`:
  - `test_check_rolls_with_seeded_dice_and_records_outcome`:
    - Plan: `Check(label="talk", who="hero", attribute="presence", skill=None, dc="moderate")`.
    - The result is `applied`, and `outcomes["talk"]` equals the outcome you get from
      `resolve_check(Dice(7), 1, 0, 12)`.
    - There is one `roll` line.
  - `test_gate_applies_skips_and_rejects`:
    - The gate on the success branch applies, or is skipped, according to the seeded
      outcome. Pick the outcomes list so one of each happens.
    - A gate on `"nope"` is dropped with `"gate on unknown check 'nope'"` in `errors`.
  - `test_rejected_op_changes_nothing`:
    - `TakeItem(item="potion", count=3)` is dropped with `"the party has only 2 potion"`.
    - The inventory is unchanged.
  - `test_coin_and_xp_come_from_tiers`:
    - `GiveCoin(size="fair")` adds `coin_amount(FAIR, 1, Dice(7), game.rewards)`.
    - `TakeCoin(size="hoard")` is dropped as unaffordable.
    - `AwardXp(size="large")` gives 80 XP at level 1.
  - `test_entities_create_update_move_and_secret_lines`:
    - Create place `"marsh-road"`, then `MoveParty("marsh-road")`, and the location is set.
    - A secret quest gives no line. `Reveal` then gives `"New quest: …"`.
    - Creating `"haske"` again is dropped with `"id 'haske' is taken"`.
  - `test_companions_and_party_limit`:
    - `AddCompanion("haske")` joins. A fifth member is dropped. `RemoveCompanion("hero")`
      is dropped.
  - `test_rest_restores_and_passes_time`:
    - A hero at `hp=3` goes to `hp=None`, and the clock goes from day 1 08:00 to day 1
      16:00 after `hours=8`.
    - `PassTime(hours=20)` from 16:00 gives day 2 12:00.
  - `test_copy_isolates_and_replays_dice`:
    - Resolve a check on `state.copy()`, then on another `state.copy()`, and both give the
      same total. The original is untouched.
  - `test_changes_reports_only_differences`:
    - After giving a potion and moving the party, `changes(original)` has
      `inventory == {"potion": 1}`, `entities == []` (a move changes no entity), and the
      new `location_id` in `state`.

- [ ] **Step 2: Run them.**
  Run: `uv run pytest -q packages/server/tests/test_resolve.py`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `state.py` and `resolve.py`.** A dispatcher looks resolvers up
  by `type(op)`. A missing resolver is a `TypeError` at import time: add a module-level
  check that every member of `Operation` has one.

- [ ] **Step 4: Run them, then** `uv run pytest -q`. Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): resolve plans with the engine and seeded dice"`

---

### Task 4: Context, prompts and lookups

**Files:**
- Create: `packages/server/src/taleweaver_server/application/brain/context.py`,
  `prompts.py` and `lookups.py`
- Test: `packages/server/tests/test_context.py`

**Interfaces:**
- Consumes:
  - `TurnState` and `TurnRecord`
  - `SystemBlock` and `LookupTool` (5a)
  - engine `sheet_stats` and `current_hp_mp`
- Produces, in `context.py`:
  - `Budgets` (a frozen dataclass of token budgets, measured as characters / 4):
    party 1200, place 400, people 800, threads 600, bag 300, recent 3000.
    `RECENT_TURNS = 6`.
  - `class ContextBuilder(budgets: Budgets = Budgets())` with:
    - `system(game: Game, instructions: str) -> tuple[SystemBlock, ...]` returns three
      blocks:
      1. `RULES`
      2. `instructions` (the role's text for these game options)
      3. the setting guide, with the game's title and premise and the pack's
         `game.setting`, and `cache=True`

      It is byte-identical for the same game and role.
    - `world(state: TurnState, recent: Sequence[TurnRecord]) -> str` returns these
      sections, in order, each headed `## <Name>` and cut at its budget with `…`:
      - **Time:** `Day {d}, {hh}:00`
      - **Party:** per member, `id`, name, level, HP and MP, attributes, skills, abilities
        and worn items
      - **Bag:** items by id and name, and coins with the currency
      - **Place:** the current place's id, name and summary
      - **People here:** people whose `place_id` is the current place, with id, name,
        attitude, summary, and whether they have a sheet
      - **Threads and quests:** active ones
      - **Recent turns:** player input and narration, oldest first. When over budget, the
        oldest turns go first.

      Any secret entity is prefixed `[secret] `.
- Produces, in `prompts.py`:
  - `RULES`: how plans work. It covers:
    - operations and gates
    - entity ids (lowercase with hyphens, never reused)
    - size tiers instead of numbers
    - never inventing ids: use lookups
    - that `follow_up` asks for one more round after results are known
  - `decide_instructions(options: GameOptions) -> str`. It includes a roll-frequency
    sentence per `RollFrequency`:
    - few: `"Roll only when failure would really matter."`
    - normal: `"Roll when the outcome is uncertain."`
    - many: `"Roll for most actions with any risk."`
  - `opening_instructions(options) -> str`. The opening must create the starting place and
    `move_party` there. It may add the people present and one opening lead or quest from
    the premise, the setting and the hero's archetype.
  - `narrate_instructions(options) -> str` covers:
    - Write in `options.narration_language`.
    - Second person, at most about 250 words.
    - Never change or add outcomes.
    - Dialogue lines are `@Speaker Name: words`.
    - When `options.suggestions` is on, end with a line `[[suggestions]]` and up to 3 lines
      `- a next move`. When it's off, the suggestions sentence is absent.
  - The exact wording is the implementer's (§17). Tests pin only the sentences quoted
    here.
- Produces, in `lookups.py`:
  - `lookup_tools(state: TurnState) -> tuple[LookupTool, ...]` returns:
    - `find_content`, with input `FindContent{kind: Literal["item","ability","creature","archetype","skill","status"] | None, words: str}`.
      It returns up to 8 lines `"{id} — {name} ({kind}, level {level}, price {price})"`
      for entries whose id or name contains every word, case-insensitively. Price appears
      only for items, through `price_of`. With no match it returns `"nothing matches"`.
    - `look_up_entity`, with input `LookUpEntity{id: str}`. It returns the entity's full
      GM view (the secret flag, summary, attitude, place, and a sheet summary), or
      `"no entity '{id}'"`.

- [ ] **Step 1: Write the failing tests** in `test_context.py`:
  - `test_system_blocks_are_stable_and_cache_the_setting`:
    - Two calls give equal tuples. Only the last block has `cache=True`. The setting text
      contains the premise.
  - `test_world_sections_and_secret_marks`:
    - It contains `"## Party"`, `"Mira"`, `"potion"`, `"## Place"` and `"wendt"`.
    - Haske appears under People here.
    - A secret quest's line starts with `"[secret] "`.
  - `test_recent_turns_drop_oldest_over_budget`:
    - With `Budgets(recent=50)` and three turns, only the newest turn's input appears.
  - `test_roll_frequency_and_suggestions_switches`:
    - `decide_instructions` contains the frequency sentence for each option.
    - `narrate_instructions(GameOptions(suggestions=False))` lacks `"[[suggestions]]"`.
    - With suggestions on, it contains it.
  - `test_lookups_find_and_describe`:
    - `find_content(kind="item", words="pot")` contains `"potion — "`.
    - `look_up_entity("haske")` mentions `"neutral"`.
    - An unknown id gives `"no entity 'zed'"`.

- [ ] **Step 2: Run them.** `uv run pytest -q packages/server/tests/test_context.py` → FAIL.

- [ ] **Step 3: Implement** the three modules.

- [ ] **Step 4: Run them, then** `uv run pytest -q`. Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): context builder, prompts and lookup tools"`

---

### Task 5: Roles, narration parsing and the turn

**Files:**
- Create: `packages/server/src/taleweaver_server/application/brain/roles.py`,
  `narration.py` and `game_master.py`
- Modify: `packages/server/tests/llm_fakes.py`. `ScriptedLLM` records each call's `Prompt`
  (it already does) and can fail mid-stream: a reply of
  `("chunks", ["Rain "], LLMUnavailableError())` streams the chunks, then raises.
- Test: `packages/server/tests/test_narration.py` and `test_game_master.py`

**Interfaces:**
- Consumes:
  - Tasks 1–4
  - `MeteredLLM` and `CheckSpend` (5a)
  - `UnitOfWorkFactory`
  - `story_block`
- Produces, in `roles.py`:
  - `@dataclass(frozen=True) class Role`:
    - `name: str`
    - `tier: Literal["main", "cheap"]`
    - `effort: Effort`
    - `max_tokens: int`
    - `call(models: tuple[str, str]) -> ModelCall`
  - The roles:

    | Role | Name | Tier | Effort | `max_tokens` | Reply |
    |---|---|---|---|---|---|
    | `DECIDE` | `decide` | main | medium | 16000 | `TurnPlan` |
    | `OPENING` | `opening` | main | medium | 16000 | `TurnPlan` |
    | `NARRATE` | `narrate` | main | low | 6000 | streamed |

    New roles are new constants, so the coordinator never changes.
- Produces, in `narration.py`:
  - `SUGGESTIONS_MARK = "[[suggestions]]"`, `MAX_SUGGESTIONS = 3`,
    `MAX_SUGGESTION_CHARS = 80`.
  - `parse_narration(text: str) -> tuple[list[NewBlock], list[str]]`:
    - Text before the mark is split into paragraphs on blank lines.
    - A line matching `^@([^:\n]{1,40}):\s*(.+)$` is a `dialogue` block with that speaker.
    - Other non-empty text is a `narration` block.
    - After the mark, lines starting with `-`, `*` or `\d+[.)]` are suggestions, stripped
      of the marker, at most 3, each cut to 80 characters.
    - With no mark, there are no suggestions.
    - A suggestions section with nothing in it gives `[]`.
  - `class LiveFilter` with:
    - `feed(chunk: str) -> str`: the text to show now. It forwards everything before the
      mark, and holds back a tail of up to `len(SUGGESTIONS_MARK) - 1` characters that
      could be the start of the mark.
    - `flush() -> str`: whatever was held back, when it never became the mark.
    - It drops `@` markers at line starts, so the live text reads naturally. A dialogue
      line shows as `Speaker: words`.
- Produces, in `game_master.py`:
  - `class TurnSink(Protocol)`:
    - `async def chunk(self, text: str) -> None`
    - `async def send(self, message: ServerMessage) -> None`

    Both must swallow delivery failures, so a turn never fails because a socket closed.
  - `LLMFor = Callable[[UUID, UUID], LLMClient]`: `(user_id, game_id)` gives a metered
    client.
  - `class GameMaster(uow_factory, llm_for: LLMFor, check_spend: CheckSpend, models: tuple[str, str], clock: Clock, builder: ContextBuilder = ContextBuilder())`
    with three methods:
    - `async opening(game_id, owner_id, sink) -> bool` runs only when the game has no turn
      record yet. It returns whether it ran.
    - `async take_turn(game_id, owner_id, text, sink) -> None`.
    - `async retell(game_id, owner_id, sink) -> None`. When there is no turn yet it raises
      `DomainError("There's nothing to retell yet.")`.
- The algorithm `take_turn` follows (and the opening, with `OPENING`, no player input and
  turn number 0):
  1. `await check_spend.execute(owner_id)`. A `SpendLimitError` propagates before any
     model call.
  2. `async with uow_factory() as uow`:
     - `lock_game`
     - `owned_game(uow, game_id, owner_id)`
     - If `turns.last` is `None`, first run the opening inside this same unit of work. A
       private `_opening(uow, …)` does it, so the opening and the action commit together.
     - `number = state.turn + 1`, then `TurnState.load`.
  3. **A planning round**, with `round` starting at 1:
     - Call `llm.structured(DECIDE.call(models), prompt, TurnPlan, lookup_tools(work))`.
     - Resolve the plan on `trial = work.copy()`.
     - If there are errors, run one repair: the same call, with the plan JSON and the
       error list added to the user message. Resolve the repaired plan on a fresh
       `work.copy()` and keep it, dropped ops and all.
     - Commit the round's state into `work`.
  4. If round 1's kept plan has `follow_up`, run round 2 the same way. Its prompt adds
     round 1's results, and it gets round 1's `outcomes` for gates. Round 2's own
     `follow_up` is ignored.
  5. **Narrate:**
     - Call `llm.stream_text(NARRATE.call(models), prompt, on_text)`.
     - `on_text` passes each chunk through `LiveFilter` to `sink.chunk`. After the call,
       `flush()` goes to the sink too.
     - The prompt holds:
       - the world context
       - the action
       - each plan's interpretation and notes
       - every `OpResult.summary`, with dropped ops listed as "did not happen: …"
       - `"Do not change these outcomes."`
  6. **Record:**
     - `parse_narration`.
     - Blocks, in order: the `player` block (action turns only), the rounds' roll and
       change lines in result order, then the narration and dialogue blocks.
     - `story.append(game_id, number, blocks, now)`.
     - `turns.add(TurnRecord(...))`, with plans, results and narration.
     - Apply `work.changes(original)`: `games.save_state`, `party.add` for joiners at the
       next position, `party.remove`, `party.save`, `inventory.change` and
       `entities.put`.
     - `games.touch(game_id, now)`, then `commit`.
  7. After the commit: `sink.send(story_block(b))` for each stored block, then
     `TurnDone(suggestions=…)`.

  Any exception before the commit leaves the unit of work uncommitted, so it rolls back,
  and then propagates. The model calls go through
  `llm_for(owner_id, game_id) = MeteredLLM(inner, uow_factory, clock, user_id=…, game_id=…)`,
  so usage is recorded even then.
- `retell`:
  1. Check spend.
  2. Under the lock, take `turns.last`.
  3. Build the narrate prompt from the stored plans and results and today's context.
  4. Stream the narration, then append a system block `"Retold:"` plus the new narration
     and dialogue blocks.
  5. `turns.set_narration`, then commit.
  6. Send the blocks and `TurnDone`.

  Earlier narration stays in the scrollback.

- [ ] **Step 1: Write the failing tests.**

  In `test_narration.py`:
  - `test_parse_paragraphs_dialogue_and_suggestions`:
    - Input: `"Rain falls.\n\n@Old Haske: Fools.\nThe ferry creaks.\n[[suggestions]]\n- Take the marsh road\n2) Ask about debts\n- a\n- b"`.
    - Blocks: `[narration "Rain falls.", dialogue "Fools." speaker "Old Haske", narration "The ferry creaks."]`.
    - Suggestions: `["Take the marsh road", "Ask about debts", "a"]`.
  - `test_parse_without_mark_and_malformed_dialogue`:
    - `"@ nobody\nplain"` gives narration only and no suggestions.
  - `test_live_filter_hides_the_suggestions_across_chunk_boundaries`:
    - Feed `["Rain. [[sugg", "estions]]\n- x"]`. The joined output plus `flush()` is
      `"Rain. "`.
    - Feed `["@Haske: hi"]` and the output is `"Haske: hi"`.
    - Feed `["a [[b"]` and `flush()` returns the held `"[[b"`.

  In `test_game_master.py`, against `memory_app` storage plus `ScriptedLLM`:
  - `test_turn_plans_resolves_narrates_and_records_in_one_go`:
    - Script a plan with a `Check` and a gated `GiveItem` potion on success, and narration
      `"You ask.\n[[suggestions]]\n- Leave"`.
    - The sink got chunks joining to `"You ask.\n"`.
    - The sent messages are `StoryBlock`s with seqs, in the order player, roll, change (if
      applied), narration, then `TurnDone(suggestions=["Leave"])`.
    - `turns.last` is number 1. `state.turn == 1`. The inventory matches the outcome.
    - There are usage rows with `role` `"decide"` and `"narrate"`.
  - `test_first_turn_runs_the_opening_first`:
    - On a fresh game, script the opening plan (create place `"wendt"`, `MoveParty`), the
      opening narration, then the action's plan and narration.
    - The opening is recorded as turn 0 and the action as turn 1.
    - `location_id == "wendt"`.
  - `test_repair_round_then_drop`:
    - First plan: `TakeItem` potion ×5. Repair plan: still ×5, plus `GiveCoin` small.
    - The decide prompt of the second call contains `"the party has only 2 potion"`.
    - The result has the take dropped and the coin applied.
    - The narrate prompt contains `"did not happen"`.
  - `test_follow_up_round_runs_once`:
    - Plan 1 has `follow_up=True` and a check. Plan 2 has `follow_up=True` too, gated on
      plan 1's label.
    - There are exactly two decide calls. Round 2's gate resolves.
  - `test_failed_narration_rolls_everything_back`:
    - Narrate replies `("chunks", ["Rain "], LLMUnavailableError())`.
    - `take_turn` raises `LLMUnavailableError`.
    - The state, turns, story, inventory and dice are unchanged.
    - The sink got `"Rain "`, and no `TurnDone` was sent.
  - `test_spend_limit_stops_before_any_model_call`:
    - The usage is over the daily limit, so `SpendLimitError` is raised and `llm.calls == []`.
  - `test_secret_quest_produces_no_story_line`:
    - `CreateEntity` with a secret quest adds no change block. The GM context of the next
      turn contains `"[secret] "`.
  - `test_retell_appends_new_telling`:
    - After a turn, `retell` streams new narration. The stored blocks start with system
      `"Retold:"`. `turns.last().narration` is the new text, and the state is unchanged.
  - `test_sink_failures_do_not_fail_the_turn`:
    - A sink whose `chunk` and `send` raise `RuntimeError` is wrapped by
      `GameMaster._safe(sink)`. The turn still commits.

- [ ] **Step 2: Run them.**
  `uv run pytest -q packages/server/tests/test_narration.py packages/server/tests/test_game_master.py`
  → FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** `roles.py`, `narration.py` and `game_master.py`. Wrap sinks with
  `_safe`. It catches `Exception` from delivery and logs it at debug level, without the
  text.

- [ ] **Step 4: Run them, then** `uv run pytest -q`. Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): the turn — decide, resolve, narrate and record, with the opening and retell"`

---

### Task 6: The play connection runs the GM

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `version.py` and
  `__init__.py`
- Modify: `packages/server/src/taleweaver_server/entrypoints/api/sessions.py`, `play.py`
  and `app.py`
- Modify: `packages/server/src/taleweaver_server/entrypoints/wiring.py`
- Modify: `packages/server/src/taleweaver_server/application/play.py` and `views.py`
- Modify: `packages/server/src/taleweaver_server/adapters/db/engine.py`
- Test: `packages/protocol/tests/test_messages.py` and
  `packages/server/tests/test_play_ws.py`

**Interfaces:**
- Produces, in the protocol:
  - `class NarrationChunk(WireModel)`: `type: Literal["narration_chunk"]`, `text: str`.
    It joins `ServerMessage`.
  - `PROTOCOL_VERSION = "1.1"`. A 1.0 client still connects (same major) and skips the
    unknown message type, which `PlayConnection.messages` already does.
- Produces, in `sessions.py`:
  - `PlaySessions.send(game_id, message) -> None`: sends to the socket attached now.
    `RuntimeError` and `WebSocketDisconnect` are swallowed, and it's a no-op when nothing
    is attached.
  - `class SessionSink(sessions, game_id)` implements `TurnSink`: `chunk` sends
    `NarrationChunk`.
- Produces, in `wiring.py`:
  - `Services.game_master: GameMaster | None`. It's built when `llm` is not `None`, with
    `llm_for = lambda user, game: MeteredLLM(llm, uow_factory, clock, user_id=user, game_id=game)`.
- Produces, in `play.py` (entrypoint):
  - **After `Welcome` and the backlog:** when `game_master` exists, the handler runs
    `opening(...)` through the sink.
  - **On `Action`:** with no GM, `placeholder_reply`, as before. Otherwise
    `take_turn(...)`.
  - **On `Command("retry")`:** `retell`. With no GM, the reply is
    `ErrorMessage(code="gm_off", message="The game master is off on this server.")`.
  - **Errors map to `ErrorMessage`, sent to the current socket:**

    | Error | `code` | `message` |
    |---|---|---|
    | `SpendLimitError` | `spend_limit` | its text |
    | another `DomainError` | `turn_refused` | `str(e)` (domain messages are written for players) |
    | `LLMUnavailableError` | `gm_unavailable` | `e.player_message` |
    | another `LLMError` | `gm_trouble` | `e.player_message` |
    | anything else | `turn_failed` | `"Something went wrong with that turn — nothing changed. Please try again."` |

    The last case is logged with `log.exception`, but without the action text.
- Changes in `application/play.py`:
  - `backlog` takes `lock_game` first, so a connection that arrives mid-turn waits for the
    commit and then sees the turn's blocks.
  - The client drops seqs it already has, so blocks also delivered by the sink appear once.
- Changes in `views.py`: `COMMANDS` gains `("/retry", "tell the last turn again, in new words")`.
- Changes in `engine.py`: `create_async_engine(..., pool_size=10, max_overflow=10)`.
  - Each running turn holds one connection and its metering briefly needs a second.
  - Comment this.

- [ ] **Step 1: Write the failing tests.**

  Protocol:
  - Add `NarrationChunk(text="Rain")` to the server round-trip parametrisation.
  - `test_version_is_1_1`.

  In `test_play_ws.py`:
  - Extend `Table` with an optional `ScriptedLLM`, passed into `build_services(llm=…)`
    through `memory_app(llm=…)`. Add the `llm` parameter to `memory_app`.
  - `test_connect_runs_the_opening_once`:
    - With a scripted opening, the first connection receives `Welcome`, then
      `NarrationChunk`s, then stored `StoryBlock`s, then `TurnDone`.
    - A second connection gets only `Welcome` plus the backlog. There is no new decide
      call.
  - `test_action_streams_then_commits`:
    - After the opening, an `Action("ask the ferryman")` yields at least one
      `NarrationChunk`, then the blocks with increasing seqs, then `TurnDone`.
  - `test_gm_errors_become_error_messages_and_keep_the_connection`:
    - Narrate raises `LLMUnavailableError`, giving `ErrorMessage(code="gm_unavailable")`.
    - A following `/party` still answers.
  - `test_spend_limit_message`:
    - The usage is over the limit, so an action gives
      `ErrorMessage(code="spend_limit", message ~ "resets at 00:00 UTC")`.
    - `ScriptedLLM.calls` is empty.
  - `test_retry_command_retells`: it gives the `"Retold:"` system block and `TurnDone`.
  - `test_without_a_model_the_placeholder_still_answers`: the existing placeholder test,
    unchanged, with `llm=None`.
  - `test_backlog_waits_for_a_running_turn`, at the application level with memory
    storage. It pins Review Focus 3:
    - One unit of work holds `lock_game` and appends a block without committing.
    - `asyncio.create_task(commands.backlog(game_id, 0))` is not done after
      `await asyncio.sleep(0.05)`.
    - After the commit, the task's result includes the block.
  - `test_sessions_send_reaches_the_current_socket`:
    - Two connections to the same game; the first is taken over.
    - `PlaySessions.send` delivers to the second only and doesn't raise.

- [ ] **Step 2: Run them.**
  `uv run pytest -q packages/protocol/tests packages/server/tests/test_play_ws.py` → FAIL.

- [ ] **Step 3: Implement.** Keep the handler's receive loop sequential: a second action
  sent during a turn is read only after the turn ends.

- [ ] **Step 4: Run them, then** `uv run pytest -q`. Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(play): the connection runs the game master, with live narration and /retry"`

---

### Task 7: The client shows narration as it is written

**Files:**
- Modify: `packages/client/src/taleweaver_client/ui/play.py`
- Test: `packages/client/tests/test_play_screen.py` and `tests/test_client_server.py`

**Interfaces:**
- Consumes: `NarrationChunk`, `ErrorMessage` codes and `TurnDone` (Task 6).
- Produces, in `PlayScreen`:
  - `#live`: a `Static` between `#main` and `#input`, hidden when empty.
  - `_busy: bool`.
  - **Behaviour:**
    - Submitting an `Action` while not busy sets busy, shows `"▸ {text}"` in `#live`, and
      sets the status to `"The game master is thinking…"`.
    - An action sent while busy is not sent. The client writes
      `"Wait for the game master to finish."` in yellow. Commands still go through.
    - A `NarrationChunk` appends to `#live`, after the pending line.
    - A stored `StoryBlock`, a `TurnDone`, an `ErrorMessage` or a reconnect clears
      `#live`.
    - `TurnDone` and `ErrorMessage` also clear busy and restore the status.
    - Committed blocks therefore replace the streamed text, as spec §12 requires.

- [ ] **Step 1: Write the failing tests.**

  In `test_play_screen.py`, using the scripted `FakeConnection`:
  - `test_live_narration_then_committed_blocks`:
    - After the action, `#live` shows `"▸ look"` and then `"Rain falls"` from two chunks.
    - When the stored narration block and `TurnDone` arrive, `#live` is empty and the
      story log has the block.
  - `test_second_action_while_busy_is_held`:
    - Two quick submits send exactly one `Action`, and the story shows the wait line.
  - `test_error_clears_live_text_and_busy`:
    - A chunk, then `ErrorMessage(code="gm_unavailable", message="… try again shortly.")`.
    - `#live` is empty, the error is in the log, and the next action is sent.
  - `test_reconnect_clears_live_text`:
    - A chunk, then a dropped connection, then a reconnect. `#live` is empty after the
      reconnect.

  In `tests/test_client_server.py`:
  - `test_pilot_plays_a_scripted_gm_turn`:
    - A real server with `ScriptedLLM` (opening plus one turn), through the `serving`
      helper.
    - The pilot opens the game and sees the opening narration. It types an action and
      sees a roll line and the narration. Suggestions show as `"1) …"`.

- [ ] **Step 2: Run them.**
  `uv run pytest -q packages/client/tests/test_play_screen.py tests/test_client_server.py`
  → FAIL.

- [ ] **Step 3: Implement** the client changes.

- [ ] **Step 4: Run the whole gate:** `uv run pytest -q`. Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): live narration and a busy turn"`

---

## Settled here (builder's calls, §17)

- **The operation set:**
  - `OpenThread`, `ResolveThread` and `UpdateQuest` are expressed as `CreateEntity` and
    `UpdateEntity` on thread and quest entities.
  - `Pay` and `Charge` become `GiveCoin` and `TakeCoin` by tier.
  - Deferred:
    - `CreateContent` (`gen:` items), to milestone 7 with loot and shops
    - `OpenShop` and `StartCombat`, to milestone 7, the screens that play them
    - `RecordFact` and relations, to 5c, the memory keeper
- **Opposed checks** need the opponent to have a sheet, as in InfinityRoll, from a
  `template` at creation.
- **The reward level** is the highest party level.
- **Story order:** the player's line, rolls and changes in result order, then the
  narration.
- **Retell:** `/retry` appends a new telling after a `Retold:` line, rather than editing
  stored blocks. Blocks are append-only, which keeps resync simple.
- **The narration markup:**
  - dialogue as `@Speaker: words`
  - suggestions after `[[suggestions]]`, as up to three lines starting with `-`
- **The spend check** is check-then-act. Two games of one player can each start a turn at
  the limit, so the overrun is bounded by one turn per game. This is accepted.
