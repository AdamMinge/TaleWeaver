# Plan 6a: Knowledge, Notes and the Command Registry — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The server answers every play-screen command from spec §9 except the
mechanic screens (milestone 7), and gives the client what it needs to render play well.

| Group | Commands |
|---|---|
| Sheets | `/stats`, `/skills`, `/abilities`, `/sheet [who]`, `/gear [who]`, `/party` |
| Knowledge | `/journal`, `/codex [name]`, `/places`, `/look <thing>`, `/recall <query>`, `/find <words>` |
| Notes | `/note <text>`, `/notes`, `/unnote <n>` |
| Diagnostics | `/cost`, `/help`, admin-only `/debug` |

What the client gets for rendering:
- roll lines tagged with their outcome, so the client can colour them
- a status line with the hero's HP, MP, purse, the time and the place

None of this ever shows a secret.

**Architecture:** Milestone 6 (spec §16) has two plans:
- **6a (this plan):** the server and protocol.
- **6b:** the client: its own command registry, the tabbed side panel (Tab and Alt+1–8),
  outcome-coloured rolls, the status line, and suggestion and resync polish.

This plan's structure:
- `application/commands.py` replaces the hard-wired `PlayCommands.panel`. It is a
  registry of small command classes (name, aliases, help, argument parsing, handler),
  as spec §12 asks. `/help` is generated from it.
- Player-facing views live in `application/views.py`. Each is built from a
  `GameWorld`, which now carries the game's entities.
- The WebSocket handler routes every `Command` except `/retry` (which needs the GM)
  through the registry.

**Tech Stack:** pydantic 2, SQLAlchemy Core with Alembic (migration 0008), FastAPI
WebSockets. Protocol version `1.2`.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §9 (exploration, sheets, knowledge, notes, secrets, diagnostics)
- §10 (`notes`, `log_lines`)
- §11 (`StatusLine`, `PanelData`, thin client)
- §12 (the command registry, the side panel's contents)

## Global Constraints

- **Secrets:** no player view, panel, status line or search result ever includes:
  - an entity with `secret=True`
  - a fact with `secret=True`
  - a memory doc with `secret=True`

  Every knowledge command has a test with a secret present.
- **Notes are the player's own.** The GM never sees them: no context section and no
  lookup includes notes.
- **The server computes every number shown** (thin client, §11). The client renders rows
  and the status line as given.
- **Protocol 1.2 only adds things:**
  - `StoryBlock.tone` (default `None`)
  - a new `StatusLine` message

  A 1.1 client ignores both.
- **Layers and confinement** are unchanged. Commands live in `application`, and the
  entrypoint only routes.
- **Error messages** for bad arguments are short sentences written for players. They never
  echo raw input longer than 40 characters.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Secrets in every knowledge path.** A secret quest, person or fact never shows in any of
   `/journal`, `/codex`, `/codex <secret name>`, `/places`, `/look <secret name>`,
   `/recall`, `/find` or the status line. A revealed entity does show.
2. **Bad and missing arguments.**
   - `/sheet nobody`, `/look`, `/unnote 99`, `/unnote x`, `/note` with nothing,
     `/note` over 500 characters, and `/codex` with no match
   - Each gives a helpful `ErrorMessage`, never a crash, and the connection stays usable.
3. **`/debug` from a non-admin** is "unknown command" (no hint that it exists). For an
   admin it shows the last turn's operations, results and token usage, secrets included,
   because the admin is the operator.
4. **`/find` across sources** (notes, codex, memory, story lines):
   - results are grouped by source and capped per source
   - a word matching nothing says so
   - story lines of the player's own game only
5. **The status line stays current.** It is sent after `Welcome`, after every turn (or
   placeholder reply, when the GM is off), after `/retry`, and after every command, so
   anything that changes HP, MP, purse, time or place is reflected. A hero at 0 HP and a
   party with no companions still render.

---

### Task 1: Protocol 1.2 — roll tone and the status line

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `version.py` and
  `__init__.py`
- Modify: `packages/server/src/taleweaver_server/domain/models.py`
  (`NewBlock.tone`, `StoredBlock.tone`)
- Modify: `adapters/db/tables.py` (`story_blocks.tone` nullable text), `repositories.py`
  (`SqlStory`), `tests/fakes.py`
- Create: `adapters/db/migrations/versions/0008_play_views.py`, which adds
  `story_blocks.tone` and `notes` (Task 4 uses the table). Its downgrade refuses while
  `notes` has rows.
- Modify: `application/brain/resolve.py` (roll lines carry their tone),
  `application/views.py` (`story_block` passes the tone through, plus `status_line(world)`)
- Test: `packages/protocol/tests/test_messages.py`, `test_version.py`,
  `packages/server/tests/test_resolve.py`, `test_repository_contract.py`, `test_views.py`
  (new)

**Interfaces:**
- `Tone = Literal["good", "mixed", "bad"]`. `StoryBlock.tone: Tone | None = None`.
- `class StatusLine(WireModel)`:
  - `type: Literal["status"]`
  - `hero: str`, `level: int`
  - `hp: int`, `max_hp: int`, `mp: int`, `max_mp: int`
  - `coins: int`, `currency: str`
  - `day: int`, `hour: int`
  - `place: str`: the current place's name, or `""` when it's unknown or secret

  It joins `ServerMessage`.
- `PROTOCOL_VERSION = "1.2"`.
- `TONE_BY_OUTCOME`: critical and success are `good`, partial is `mixed`, fail is `bad`.
  Resolve's `Check` and `OpposedCheck` lines set it. An opposed check is `good` when the
  party wins.
- `status_line(world: GameWorld) -> StatusLine` uses the hero, meaning `world.party[0]`.

- [ ] **Step 1: Write the failing tests.**
  - Round trips for `StoryBlock(..., tone="good")` and a `StatusLine`, plus
    `test_version_is_1_2`.
  - `test_roll_lines_carry_their_tone` in `test_resolve.py`: the seeded check's line has
    `TONE_BY_OUTCOME[outcome]`, and change lines have `None`.
  - Contract: the story tone survives `append` and `after`.
  - In `test_views.py`:
    - `test_status_line_from_the_world`: Mira's HP and MP, 50 crowns, day 1 08:00, place
      `"Wendt"`.
    - A secret current place gives `""`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Bump the client tests that read `PROTOCOL_VERSION` through the
  constant (5b already did that).

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(protocol): roll tone and the status line (1.2)"`

---

### Task 2: The command registry, and the sheet commands

**Files:**
- Create: `packages/server/src/taleweaver_server/application/commands.py`
- Modify:
  - `application/games.py`: `GameWorld.entities: tuple[Entity, ...]`, loaded by
    `LoadGameWorld`
  - `application/play.py`: `PlayCommands.panel` is removed, and `PlayCommands` keeps
    `placeholder_reply` and `backlog`
  - `application/views.py`: the panels
  - `entrypoints/api/play.py`: `Command` routes through the registry
  - `entrypoints/wiring.py`: `Services.commands: CommandRegistry`
- Test: `packages/server/tests/test_commands.py` (new), `test_play_ws.py`

**Interfaces:**
- `@dataclass(frozen=True) class CommandContext`:
  - `world: GameWorld`
  - `user: User`: the player, whose role decides admin-only commands
  - `uow_factory: UnitOfWorkFactory`
  - `clock: Clock`
  - `embedder: Embedder | None`
- `class Command(Protocol)`:
  - `name: str`
  - `aliases: tuple[str, ...]`
  - `usage: str`, e.g. `"/sheet [who]"`
  - `help: str`
  - `admin_only: bool`
  - `async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]`
- `class CommandError(DomainError)` carries a player-facing message. The registry turns it
  into `ErrorMessage(code="bad_command", message=...)`.
- `class CommandRegistry(commands: Sequence[Command], load_world, uow_factory, clock, embedder)`
  with `async run(game_id, user, name, args) -> list[ServerMessage]`:
  - It resolves the name or an alias, case-insensitively and with a leading `/` removed.
  - It loads the world, then runs the command.
  - An unknown name, or an `admin_only` command for a non-admin, gives
    `ErrorMessage(code="unknown_command", message="unknown command: /{name} — /help lists them")`.
  - `help_rows() -> list[tuple[str, str]]` returns the `(usage, help)` of every command
    visible to that user, sorted.
- **`who` resolution, shared:** `member(world, args) -> CharacterSheet`.
  - With no argument it is the hero.
  - Otherwise it's a case-insensitive prefix of a party member's id or name.
  - No match raises `CommandError(f"No one in the party is called {arg[:40]}.")`.
  - More than one match raises `CommandError("Which one? " + names)`.
- **Commands in this task.** Each returns one `Panel`:

  | Command | Panel |
  |---|---|
  | `party` | the existing party panel |
  | `inventory` (alias `inv`) | the existing inventory panel |
  | `sheet [who]` | level and XP (`"{xp} / {next}"`), HP, MP, every derived stat, unspent attribute and skill points, ability picks |
  | `stats [who]` | the five attributes, with gear-adjusted values as `"4 (5)"` when they differ |
  | `skills [who]` | each skill with rank and its attribute, or `"no skills yet"` |
  | `abilities [who]` | learned abilities, with MP cost and target, then `"can learn"` rows for known but unlearned ones |
  | `gear [who]` | each slot with its item name, or `—` |
  | `cost` | as before |
  | `help` | `help_rows()` |

  Panel ids follow the side panel tabs in 6b: `stats`, `skills`, `abilities`, `gear`,
  `inventory`, `journal`, `codex`, `notes`, plus `party`, `sheet`, `help` and `cost`.

- [ ] **Step 1: Write the failing tests** in `test_commands.py`, with the memory store and a
  created game (hero Mira, soldier), plus a companion added directly:
  - `test_sheet_stats_skills_abilities_gear_for_hero_and_companion`: the expected rows;
    `"/stats ha"` picks Haske.
  - `test_unknown_member_and_ambiguous_prefix_are_command_errors`
  - `test_aliases_and_case`: `/INV` gives the inventory panel.
  - `test_unknown_and_admin_only_look_the_same_to_players`: register a stub admin-only
    command. A player gets the same `unknown_command` text as for `/nope`, and an admin
    runs it.
  - `test_help_lists_what_this_user_may_run`
  - In `test_play_ws.py`, the existing panel tests still pass through the registry, and
    `test_bad_command_arguments_keep_the_connection` covers `/sheet nobody` then `/party`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(play): a command registry with the sheet commands"`

---

### Task 3: Knowledge — journal, codex, places, look, recall

**Files:**
- Modify: `application/commands.py`, `application/views.py`
- Test: `packages/server/tests/test_commands.py`

**Interfaces:**
- **`journal`:**
  - "Quests" lists active non-secret quests, with summaries.
  - "Leads" lists active non-secret threads.
  - "Done" lists the resolved or failed ones, marked `✓` or `✗`.
  - With none at all, the row is `("—", "nothing yet")`.
- **`codex [name]`:**
  - Without a name: the non-secret people, places and factions known, grouped, with a
    one-line summary each.
  - With a name: the closest entity by case-insensitive prefix, then by substring. Its
    kind, attitude (for people), where it is, and its summary, then every current
    non-secret fact whose subject it is.
  - No match: `CommandError("Nothing in the codex matches {name}.")`.
- **`places`:** known non-secret places. The current one is marked `"(here)"`, and the
  people there are listed under it.
- **`look <thing>`:** the first match among:
  1. a non-secret entity, shown as for `/codex <name>`
  2. a party member, shown as their `/sheet`
  3. an item the party holds or wears, shown with `item_text(item, registry)`: the name,
     the slot, the attack as `"{source} {power}"` if it has one, modifiers as
     `"defense +4"`, and use effects as `"{effect key} {power}"` (for example
     `"heal 10"`). Then the price, from `price_of`.

  No argument: `CommandError("Look at what? Try /look <name>.")`. No match:
  `CommandError("You see no {thing} here.")`.
- **`recall <query>`:** `memory.search(game_id, query, vector, limit=8, secrets=False)`.
  The vector comes from `ctx.embedder.embed_query` with a 2-second timeout, else `None`.
  Rows are `("turn {n}", text)`. Nothing found: `("—", "Nothing comes to mind.")`.
- Views take only non-secret data. A shared helper `known(world)` returns the non-secret
  entities, and every knowledge view starts from it.

- [ ] **Step 1: Write the failing tests.** These use a world with:
  - Wendt (here), a secret cave, Haske (friendly, at Wendt) and a secret smuggler
  - an active quest, a secret quest, a resolved lead
  - non-secret and secret facts about Haske and the smuggler

  The tests:
  - `test_journal_shows_known_quests_leads_and_done`: no secret.
  - `test_codex_lists_and_describes_without_secrets`: `/codex has` shows Haske with the
    non-secret fact only. `/codex smug` is "Nothing in the codex matches".
  - `test_places_marks_here_and_lists_people`: the cave is absent.
  - `test_look_finds_entity_member_or_item`: `/look potion` gives its price. `/look`
    alone, and `/look dragon`, are errors.
  - `test_recall_is_player_safe`: the secret fact never appears, even when it is the best
    match. With an embedder that raises, `/recall` still answers.
  - `test_revealing_makes_it_show`: after setting `secret=False` on the smuggler, it is in
    `/codex`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(play): journal, codex, places, look and recall"`

---

### Task 4: Notes and `/find`

**Files:**
- Modify: `domain/models.py` (`Note`), `domain/ports.py` (`NoteRepository`,
  `StoryRepository.search`, `UnitOfWork.notes`)
- Modify: `adapters/db/tables.py` (`notes`, created by migration 0008), `repositories.py`
  (`SqlNotes`, `SqlStory.search`), `unit_of_work.py`, `tests/fakes.py`
- Modify: `application/commands.py`
- Test: `packages/server/tests/test_repository_contract.py`, `test_commands.py`

**Interfaces:**
- `Note`: `game_id`, `number: int` (1, 2, 3… per game: the highest current number plus
  one), `text`, `created_at`.
- `NoteRepository`:
  - `add(game_id, text, at) -> Note`: the next number is the highest ever used plus one,
    and it's called under `lock_game`
  - `list(game_id) -> list[Note]`
  - `delete(game_id, number) -> bool`
- The `notes` table:
  - Primary key `(game_id, number)`, with the `game_id` foreign key cascading.
  - Notes keep their numbers after an `/unnote`, so a player's `#3` stays `#3`.
- `StoryRepository.search(game_id, words: Sequence[str], limit) -> list[StoredBlock]`:
  blocks whose text contains every word, case-insensitively (SQL `ILIKE` per word), newest
  first.
- **Commands:**
  - `note <text>` adds the note and replies `("Noted", "#{n}: {text}")`. Empty or over 500
    characters: `CommandError`.
  - `notes` lists every note as `("#{n}", text)`, or `("—", "no notes yet")`.
  - `unnote <n>` deletes it. A non-number or a missing number gives
    `CommandError("There's no note #{n}.")`.
  - `find <words>`:
    - Sources, in this order: notes, codex (non-secret entities whose name or summary
      matches), memory (`search(..., secrets=False)`), and the story (`story.search` over
      narration and dialogue).
    - Each source is capped at 5. Rows are `("{source}", text cut to 120 characters)`.
    - Nothing anywhere: `("—", "Nothing found for {words}.")`.
    - Words follow `search_words` (5c). Fewer than one usable word gives
      `CommandError("Find what? Give a word of three letters or more.")`.

- [ ] **Step 1: Write the failing tests.**
  - Contract `test_notes_number_list_delete`: numbers 1 and 2; deleting 1 leaves 2; another
    game's notes stay separate.
  - Contract `test_story_search_matches_all_words_in_one_game`
  - `test_note_notes_unnote_and_errors`
  - `test_notes_never_reach_the_gm`: after `/note`, the next turn's decide prompt doesn't
    contain the note text.
  - `test_find_groups_sources_caps_and_hides_secrets`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(play): the player's notes and /find across everything they know"`

---

### Task 5: The status line on the wire, and `/debug`

**Files:**
- Modify: `entrypoints/api/play.py`. It sends `status_line(world)` after `Welcome` and
  the backlog (and any recap or opening), and again after every `Action`, `/retry` and
  command. The world is reloaded each time.
- Modify: `application/commands.py`, adding the admin-only `debug`
- Test: `packages/server/tests/test_play_ws.py`, `test_commands.py`

**Interfaces:**
- `debug` (admin only) gives a `Panel(panel="debug")` for the last `TurnRecord`:
  - one row per operation, `("op {round}.{index}", op JSON cut to 200 characters)`
  - one row per result, `("→ {status}", summary)`
  - one row per usage record of that game since the turn's `created_at`, as
    `("tokens {role}", "{model}: in {i} · out {o} · cached {r} · ${cost}")`
  - no turn yet: `("—", "no turns yet")`

  It is the one view allowed to show secrets, because the admin operates the server.
- **When the status line is sent:**
  - after the connection's start-up sequence
  - after each `Action` (with or without a GM), `/retry` and `Command`
  - after a GM error too, because the state might have moved: an opening may have
    committed before a later step failed

  The client treats the newest one as current.

- [ ] **Step 1: Write the failing tests.**
  - `test_status_line_after_welcome_and_each_turn`:
    - On connect: `Welcome`, the backlog, then `StatusLine` (hero `"Mira"`, 50 `"gold"`).
    - After a scripted turn that gives coin: the turn's blocks, `TurnDone`, then a
      `StatusLine` with the new coins.
  - `test_status_line_after_a_command`
  - `test_debug_for_admin_only`: a player gets `unknown_command`. An admin (`add_user`
    with role admin, owning the game) sees op and result rows and a `tokens` row.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(play): the status line after every change, and /debug for admins"`

---

## Settled here

- **One registry.** Commands are classes registered in `application/commands.py`. `/help`
  comes from it, and admin-only commands are invisible to players.
- **Knowledge views** start from the same non-secret set, `known(world)`.
- **`/find` order:** notes, codex, memory, story. Each is capped at 5 and cut to 120
  characters.
- **Note numbers** are never reused while a higher note exists. A deleted top note's
  number may come back.
- **The status line** is recomputed by the server and sent after anything that may have
  changed it. The client never computes it.
