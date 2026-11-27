# Plan 7a: Fights on the Server — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The game master can start a fight, and the server plays it out.
- The engine runs the fight on its timeline.
- The player chooses each party member's action from the legal ones.
- Ordinary enemies follow the rule policy, and bosses are played by a **tactician** role,
  which falls back to the policy on any failure.
- When the fight ends:
  - victory gives XP, loot and coin
  - defeat follows the game's permadeath option
  - fleeing gives nothing
- An **aftermath** narration tells how it went, and the game carries on.

**Architecture:** Milestone 7 (spec §16) has four plans:
- **7a (this plan):** fights on the server.
- **7b:** the client's fight and loot screens.
- **7c:** shops and haggling.
- **7d:** gear, level-up and camp.

This plan's structure:
- **A fight is stored as its setup plus every move made** (`PendingFight` in
  `game_state.pending_fight`). Each step rebuilds the engine by replaying the moves.
  The game's dice are seeded and the engine is deterministic (2b's parity tests), so a
  replay is exact. This needs no engine serialization and survives restarts and
  reconnects.
- **`application/fight.py`** owns starting, viewing and acting.
- **The protocol** gains `ScreenState` (a typed `FightView` the server computes in full)
  and `ScreenIntent` (the player's pick among the offered choices). The client never works
  out what is legal.

**Tech Stack:** `taleweaver_engine.combat` (`CombatEngine`, `choose_action`,
`IllegalActionError`), `taleweaver_engine.encounter.rate`, the 5b brain
(`GameMaster`, `Role`, `TurnPlan`), and pydantic 2.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §7 (timeline combat, policy, encounter rating)
- §8.1 (`StartCombat` operation)
- §8.2 (tactician, aftermath narrator)
- §9 (combat features, permadeath)
- §11 (`ScreenState` / `ScreenIntent`, thin client)
- §10 (`game_state.pending_fight`)

## Global Constraints

- **Replay is the truth.**
  - A `PendingFight` holds:
    - the party and foe sheets at the start
    - the inventory at the start
    - `can_flee`, and which foes are bosses
    - the dice snapshot at the start
    - every move in order, each with the actor id and a serialized action
  - Rebuilding means: `CombatEngine(...)`, then for each move, `next_turn()` must return
    that actor, followed by `act(...)`.
  - A mismatch is a bug: raise, and the turn rolls back.
- **One fight at a time per game.** While `pending_fight` is set:
  - free-text actions are refused with "You're in a fight — choose what to do on the fight
    screen."
  - commands still answer
  - `/retry` is refused
- **Thin client:**
  - `FightView` carries every number shown.
  - Choices are numbered labels. The intent sends the choice's index, which is checked
    against the legal actions of the actor whose turn it is.
- **Tactician:**
  - It is called only for bosses.
  - It picks an index from the boss's legal actions.
  - Any `LLMError`, any out-of-range index, or a spend limit reached means the rule policy
    picks instead.
  - It never fails the fight.
  - Its calls go through `MeteredLLM`.
- **Ending a fight**, in the spirit of InfinityRoll's aftermath:
  - **Victory:** XP from the engine's `CombatResult.xp` goes to every member still
    standing. Loot is added to the inventory, then coin to the purse.
  - **Fallen members:**
    - without permadeath, they get up with 1 HP
    - with permadeath, a fallen companion leaves the party (their entity's status becomes
      `gone`), and a fallen hero ends the game
  - **Defeat with permadeath** ends the game. Without permadeath the party gets up with
    1 HP.
  - **Fled:** no rewards.
  - The game's dice continue from the fight's final dice.
- **Reply schemas** stay within the structured-output limits: no nullable fields, 16 union
  parameters or fewer and 24 optional parameters or fewer per request (5b's
  `test_a_decide_request_fits_the_structured_output_limits` covers the new operation).
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Replay fidelity.** After N intents, a rebuilt engine equals the one that acted. This
   holds for the HP, MP, statuses and timeline order the view shows, and for the outcome.
   This includes fights with ability cooldowns, statuses that skip turns, and fleeing.
2. **Bad intents.**
   - Every one of these gives an `ErrorMessage`, the fight unchanged:
     - an index out of range
     - an intent when no fight is pending
     - an intent for a screen that isn't open
     - two intents racing
   - The connection stays usable.
3. **A tactician that fails or lies** (raises, returns index 99, or the spend limit is hit)
   means the policy acts, and the fight goes on.
4. **The end of a fight,** in each case:
   - victory with a member down
   - defeat with permadeath off and on
   - a fallen hero with permadeath
   - fled

   Each changes sheets, inventory, purse, party and game status exactly as above, in one
   transaction. If the aftermath narration then fails, the results stay recorded and the
   player sees a plain summary instead.
5. **A reconnect mid-fight.** The new connection gets `Welcome`, the backlog, then the
   fight's `ScreenState`, and can carry on.
6. **A `StartCombat` that can't work** (the party all down, or unknown creature ids) is
   dropped by Resolve, which triggers the repair round. It never starts a broken fight.

---

### Task 1: Protocol 1.3 — the fight screen on the wire

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `version.py` and
  `__init__.py`
- Test: `packages/protocol/tests/test_messages.py`, `test_version.py`

**Interfaces:**
- `class FightCombatant(WireModel)`:
  - `id`, `name`, `side: Literal["party", "enemy"]`
  - `hp`, `max_hp`, `mp`, `max_mp`
  - `alive: bool`, `boss: bool`
  - `statuses: list[str]`: status names, with stacks as `"Bleeding ×2"`
- `class FightChoice(WireModel)`: `index: int` and `label: str`, for example
  `"Attack Wolf A"`, `"Fireball → all foes"`, `"Potion → Mira"`, `"Defend"`, `"Flee"`.
- `class FightView(WireModel)`:
  - `actor: str`: the name of the party member whose turn it is, or `""` when it's over
  - `combatants: list[FightCombatant]`
  - `next_up: list[str]`: the next 8 names on the timeline
  - `choices: list[FightChoice]`
  - `log: list[str]`: the event texts since the last view, at most 30
  - `outcome: Literal["", "victory", "defeat", "fled"]`
  - `rating: str`: for example `"fair (64% win)"`, set at the start
- `class ScreenState(WireModel)`: `type: Literal["screen"]`, `screen: Literal["fight"]`,
  `view: FightView`.
- `class ScreenIntent(WireModel)`: `type: Literal["intent"]`, `screen: Literal["fight"]`,
  `choice: int`. It joins `ClientMessage`.
- `ScreenState` joins `ServerMessage`.
- `PROTOCOL_VERSION = "1.3"`. A 1.2 client skips `ScreenState`, and a 1.2 server answers
  `ScreenIntent` with `bad_message`.

- [ ] **Step 1: Write the failing tests:** round trips for both messages, `test_version_is_1_3`,
  and `ScreenIntent` parsing as a client message.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Client tests that read `PROTOCOL_VERSION` need no change.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(protocol): the fight screen (1.3)"`

---

### Task 2: The fight service — start, replay, view and act

**Files:**
- Create: `packages/server/src/taleweaver_server/application/fight.py`
- Modify: `packages/server/src/taleweaver_server/domain/models.py`. Typed accessors read
  `GameState.pending_fight` (a dict in storage) as a `PendingFight`.
- Test: `packages/server/tests/test_fight.py` (new)

**Interfaces:**
- `class Move(BaseModel)` (frozen):
  - `actor: str`
  - `kind: Literal["attack", "ability", "item", "defend", "flee"]`
  - `target: str = ""`, `ability: str = ""`, `item: str = ""`, `targets: tuple[str, ...] = ()`

  It converts both ways: `to_action()` and `Move.of(actor, action)`.
- `class PendingFight(BaseModel)` (frozen):
  - `party: tuple[CharacterSheet, ...]`, `foes: tuple[CharacterSheet, ...]`
  - `bosses: frozenset[str]`: foe sheet ids
  - `inventory: dict[str, int]`, `can_flee: bool`
  - `dice: dict[str, Any]`
  - `moves: tuple[Move, ...] = ()`
  - `rating: str`, `started_turn: int`
  - `seen: int = 0`: log events already shown
- `rebuild(fight, registry) -> CombatEngine`: it replays, raising `FightReplayError` on a
  mismatch.
- `fight_view(engine, fight, registry) -> FightView`:
  - `actor` and `choices` belong to the party member whose turn it is, which needs a
    `next_turn()` peek. Take it on a throwaway rebuild, or keep the turn the replay ended
    on.
  - Choices are numbered in `engine.legal_actions(actor)` order, with labels from
    combatant names, ability and item names, and target names.
- `class FightService(uow_factory, clock, tactician: Tactician | None)`:
  - `async start(uow, game_id, pending: PendingFight) -> None` is called from Record (Task
    3). It sets `state.pending_fight`.
  - `async view(game_id, owner_id) -> ScreenState | None`
  - `async act(game_id, owner_id, choice: int) -> FightStep` runs under `lock_game`:
    1. rebuild
    2. check that `choice` is in range for the current party actor
    3. act
    4. while it's an enemy's turn and the fight isn't over: choose (tactician for a boss,
       else `choose_action`), act, and record the move
    5. persist the moves and `seen`
    6. if the fight is over, run `_finish` in the same unit of work
  - `FightStep` holds `screen: ScreenState` and `ended: FightEnd | None`.
- `FightEnd`: `outcome`, `xp`, `loot: tuple[str, ...]`, `coins`, `fallen: tuple[str, ...]`,
  `level_ups: tuple[str, ...]`, `game_over: bool`.
- `_finish(uow, world, engine, fight)` applies the result per the Global Constraints. It
  sets `pending_fight=None`, sets `state.dice` to the engine's dice snapshot, and sets the
  game's status to `ended` when the game is over.
- `Tactician = Callable[[CombatEngine, Combatant, list[Action]], Awaitable[int]]` is the
  boss's pick (Task 4 builds it). `None`, or any exception, falls back to `choose_action`.
- `class FightError(DomainError)` covers these, each with a player sentence:
  - no fight in progress
  - a choice that isn't on the list
  - a fight that isn't the party's turn

- [ ] **Step 1: Write the failing tests** with the base test pack, adding a creature (a wolf
  with a bite, and loot of a potion at 100%), hero Mira, and memory storage.
  - `test_view_lists_the_heroes_choices`: attack each wolf, defend and flee, in that order
    and with those labels. `actor == "Mira"`, and `next_up` has 8 names.
  - `test_replay_equals_the_live_engine`: after five scripted choices, `rebuild` gives the
    same combatant HP and MP, the same `next_up` and the same log length as an engine
    driven directly with the same seed.
  - `test_bad_choice_and_no_fight_are_fight_errors`: an index out of range leaves the
    moves unchanged.
  - `test_victory_gives_xp_loot_coin_and_keeps_the_dice`: drive the fight to a win.
    `pending_fight is None`, the XP and the potion are added, the coins go up, and
    `state.dice` equals the engine's final snapshot.
  - `test_a_fallen_companion_without_permadeath_gets_up` and
    `test_with_permadeath_a_fallen_companion_leaves_and_a_fallen_hero_ends_the_game`: use a
    stacked fight (wolf power raised) and choose defend until the end.
  - `test_fleeing_gives_nothing`
  - `test_a_failing_tactician_falls_back_to_the_policy`: a tactician that raises, and one
    returning 99, both still give a legal move recorded for the boss.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(fight): fights stored as moves, replayed, viewed and played"`

---

### Task 3: Starting a fight from a turn

**Files:**
- Modify: `packages/server/src/taleweaver_server/domain/plan.py` (`StartCombat`),
  `application/brain/resolve.py` (its resolver), `application/brain/prompts.py` (`RULES`),
  `application/brain/game_master.py` (Record starts the fight; free-text turns and
  `/retry` are refused while a fight is pending)
- Test: `packages/server/tests/test_resolve.py`, `test_plan.py`, `test_game_master.py`

**Interfaces:**
- `class FoeSpec(_Strict)`:
  - `creature: str`: a creature content id
  - `name: str`: `""` keeps the creature's name
  - `boss: bool`
- `class StartCombat(_Op)`: `op: Literal["start_combat"]`, `foes: list[FoeSpec]`,
  `can_flee: bool`, `reason: str`. It joins `Operation`.
- **The resolver:**
  - The fight must have 1 to 6 foes, and every creature id must be known.
  - At least one party member must have HP above 0.
  - There can be only one `StartCombat` per turn, and none while a fight is pending.
  - Foe sheets come from `from_creature(creature, id=f"{creature.id}", name=...)`; the
    engine numbers duplicates.
  - `rating = rate(party, foes, registry, inventory, seed=<from the turn's dice>, runs=40)`.
    The summary says `"a {label} fight begins: {foes} ({rating})"`.
  - It stores the setup on `TurnState.fight: PendingFight | None`.
  - It adds the change line `"A fight begins!"`.
- **Record:** when the work state has a `fight`, `FightService.start` runs inside the
  turn's unit of work. The fight's dice snapshot is taken after the turn's own rolls.
- **While a fight is pending:**
  - `take_turn` raises `DomainError("You're in a fight — choose what to do on the fight screen.")`
    before any model call.
  - `retell` raises `DomainError("Not during a fight.")`.
- `RULES` gains two lines:
  - "To start a fight, use `start_combat` with creature ids (look them up). Its result
    rates the danger: prefer fair or hard fights; the engine plays it out, and you will
    narrate the aftermath."
  - "Never narrate a fight's blows yourself."

- [ ] **Step 1: Write the failing tests.**
  - `test_start_combat_validates_and_rates`: two wolves give a pending fight with a
    rating. An unknown creature id is dropped with `"unknown creature 'dragon'"`. A second
    `start_combat` in one plan is dropped.
  - `test_turn_starts_a_fight_and_then_refuses_free_text`: a scripted plan with
    `start_combat` stores `state.pending_fight`. The next `take_turn` raises the "in a
    fight" `DomainError` without calling the model.
  - The plan-limits test stays at 16 unions or fewer.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): the GM starts fights, rated by simulation"`

---

### Task 4: The tactician and the aftermath

**Files:**
- Modify: `application/brain/roles.py`:
  - `TACTICIAN = Role("tactician", "main", "low", 4_000)`
  - `AFTERMATH = Role("aftermath", "main", "low", 4_000)`
- Modify: `application/brain/prompts.py` (`tactician_instructions`,
  `aftermath_instructions(options)`), `application/fight.py` (`make_tactician`,
  `narrate_aftermath`)
- Modify: `domain/plan.py`: `TurnRecord.kind` gains `"fight"`
- Test: `packages/server/tests/test_fight.py`

**Interfaces:**
- `TacticReply(_Strict)`: `choice: int` and `line: str`. The line is an optional battle
  line the boss shouts, or `""`.
- `make_tactician(llm, models) -> Tactician`:
  - The prompt holds:
    - the boss's sheet
    - each combatant's name, side, HP and statuses
    - the numbered legal actions, labelled as the view labels them
  - Effort is low. It returns `reply.choice`.
  - A non-empty `line` is added to the fight log as `'{boss}: "{line}"'`.
  - The caller handles any failure by falling back to the policy.
- `async narrate_aftermath(uow, game, end: FightEnd, fight, sink) -> list[StoredBlock]`:
  - It streams the aftermath through the sink, as `NarrationChunk`s. The prompt holds:
    - the outcome
    - the foes
    - the XP, level-ups, loot and coin
    - who fell
    - the fight's last 10 log lines
  - It stores the blocks and a `TurnRecord(kind="fight", number=state.turn + 1, …)`, with
    the change lines `"+{xp} XP"`, `"+1 {item}"`, `"+{coins} {currency}"` and
    `"{name} reaches level {n}"`. It moves `state.turn` on.
  - **On an `LLMError`:** it stores a plain system summary instead, for example
    `"Victory. +40 XP, +1 Potion, +12 crowns."`, and still records the turn. The fight's
    results were already applied by `_finish`.
- `FightService.act` calls `narrate_aftermath` in its own unit of work right after the
  fight ends. A failure there is logged and never undoes the result.

- [ ] **Step 1: Write the failing tests.**
  - `test_boss_turns_ask_the_tactician`: a scripted `TacticReply(choice=0, line="Die!")`
    gives the boss's move, matching legal action 0. The log contains the shouted line.
  - `test_victory_is_narrated_and_recorded`: the aftermath narration streams. The stored
    blocks are the change lines then the narration. There is a turn record of kind
    `fight`, and `state.turn` moved on.
  - `test_a_failed_aftermath_keeps_the_results_and_says_so_plainly`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(fight): bosses played by a tactician, and the aftermath narrated"`

---

### Task 5: Fights on the connection

**Files:**
- Modify: `entrypoints/api/play.py`:
  - `ScreenIntent` goes to `FightService.act`.
  - The `ScreenState` is sent after a turn that started a fight, after each intent, and on
    connect when a fight is pending, after the backlog and before the status line.
  - A fight's end is followed by the aftermath, `TurnDone` and the status line.
- Modify: `entrypoints/wiring.py` (`Services.fights: FightService`, with the tactician
  when a model is configured)
- Test: `packages/server/tests/test_play_ws.py`, `tests/test_client_server.py`

**Interfaces:**
- **Errors:**
  - `FightError` and `DomainError` from an intent become
    `ErrorMessage(code="bad_intent", message=...)`.
  - Anything else is logged and becomes `ErrorMessage(code="turn_failed", ...)`, as for
    turns.
- **Intents** are handled one at a time on the connection, like actions, so two intents
  never race. The game lock also guards against a second connection.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_fight_from_start_to_victory_over_the_wire`. With a scripted GM:
    1. The opening is played.
    2. A turn's plan has `start_combat` (one weak creature), and the turn's messages end
       with `TurnDone`, a `ScreenState` and a `StatusLine`.
    3. Intents pick "Attack" until the screen's `outcome == "victory"`.
    4. Then come the aftermath `NarrationChunk`s, the blocks, `TurnDone` and a
       `StatusLine` with more coin.
  - `test_reconnecting_mid_fight_shows_the_fight`
  - `test_bad_intents_keep_the_connection`: an index of 99, an intent with no fight, and
    then `/party` still answers.
  - `test_free_text_during_a_fight_is_refused`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(play): fights over the connection, with reconnect"`

---

## Settled here

- **A fight is its setup plus its moves.** Each step replays them on the seeded engine.
  There is no engine serialization, and nothing about a fight lives only in memory.
- **The player picks by index** from the server's numbered choices. That index is checked
  against the engine's legal actions every time.
- **Bosses get the tactician**, with the policy behind it. Ordinary foes use the policy.
- **The aftermath is a turn of its own** (kind `fight`), so the story, recent turns and
  memory see it like any other turn.
- **Loot goes straight into the bag** in 7a. 7b's loot screen shows what was won and lets
  the player drop items they don't want. (Taking a subset is 7b's call.)
