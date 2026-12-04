# Test mode (sandbox scenarios) and one name per command

Date: 2026-12-04. Owner's request, this conversation. The main spec
(`2026-11-26-taleweaver-design.md`) and the inline client design
(`2026-11-28-inline-client-design.md`) still hold; this adds to them.

## 1. Intent

The owner wants to **open the game's mechanics directly and play them by hand** to check
how they look, how they work and how they balance — a fight, a shop, levelling, gear,
camp — without first steering a real game, with the GM, into that situation. In their
words: "open app (client) in separated mod for that where we will have those prepared
scenarios to select and to play."

Separately, every command has **one name**: today `/inv` duplicates `/inventory` and
`/q`, `/exit` duplicate `/quit`. The owner wants only the full names.

## 2. Goals, non-goals, anti-goals

**Goals**
- `taleweaver sandbox` opens a test mode: log in, pick a prepared scenario from a list,
  play it with the **real server rules** (damage, prices, haggle dice, levelling maths).
- Scenarios are small YAML files in the repo; adding one means writing a file.
- Test mode costs nothing: **no GM** — no LLM call of any kind is made for a test game
  (the local embedding model behind `/recall` is free and may run).
- Each command has exactly one name, the full one.

**Non-goals**
- Testing the GM's narration or the tactician (they need the model; the bench covers
  models).
- Editing a scenario from the client, or saving a played scenario.
- Fake, offline screens in the client (rejected: they can't show balance).

**Anti-goals** (a failure even if it works)
- Test games mixed into a player's (or the admin's) normal games list.
- Any path by which a test game calls an LLM and spends money.
- Players reaching test mode, or test-mode loot reaching a real game.
- Old typed aliases silently doing something else (an unknown command is an error).

## 3. Approaches considered

- **A. Scenarios on the server, a test mode in the client — chosen by the owner.** Real
  rules, real screens, scenarios as YAML the server reads.
- **B. Fake screens in the client.** Canned view data, no server. Rejected: nothing
  resolves, so no balance — half of what the owner wants.
- **C. Admin cheat commands inside a running game** (`/spawn`, `/give`, `/xp`). Rejected:
  the owner wants a separate mode with prepared scenarios, not edits to a running game.

## 4. Decisions made by the owner

- Approach A.
- A separate client mode, not a command inside a running game.
- **No GM in test mode.**
- Admin-only is acceptable ("not required"); the designer chose it (below).

## 5. The design

### 5.1 One name per command

- Server: the command registry drops aliases: `Command.aliases` and every `aliases=`
  go; `/inv` is removed (`/inventory` stays). An old alias is an unknown command
  (the existing text, unchanged: `unknown command: /inv — /help lists them`).
- Client: the local command `quit` loses `q` and `exit`.
- Protocol: `CatalogEntry.aliases` **stays on the wire** (always `[]`) so 1.8 clients
  keep validating; the client stops reading it. No protocol bump for this part.
- Help and suggestions show one name per command.

### 5.2 Scenarios (server)

- Folder: `packages/server/src/taleweaver_server/sandbox/scenarios/*.yaml`, shipped in
  the package (so in the image). One file per scenario; the file name (without `.yaml`)
  is its id.
- Each file (validated by a strict pydantic model; unknown keys are errors):

  ```yaml
  title: "Fight · two wolves"
  summary: "level 1 hero, a potion"
  pack: warhammer_fantasy          # a built-in pack id
  hero: {archetype: imperial_soldier, name: Mira, level: 1,
         attribute_points: 0, skill_points: 0, ability_picks: 0,
         hp: null,                  # null: full; a number: hurt
         equipment: null}           # null: the class's; else slot -> item id (exact)
  companions:                       # optional; each like the hero, plus an id
    - {id: hal, archetype: rat_catcher, name: Hal, level: 1}
  inventory: {potion: 1}            # item id -> count: the WHOLE bag (exact)
  coins: 20                         # exact
  merchant:                         # optional: a merchant here with this stock
    {id: haske, name: Old Haske, attitude: neutral, stock: {sword: 1, potion: 5}}
  opens:                            # exactly one of these
    fight: {foes: [{creature: wolf}, {creature: wolf, name: "", boss: false}],
            can_flee: true}
    # or: shop: haske | gear: hero | levelup: hero | camp: true
  ```

- **The scenario is the state, exactly** (designer's call, from "exactly that state"):
  the class's starting bag and the 50 starting coins are replaced by the scenario's
  `inventory` and `coins`; equipment is the class's unless the scenario gives it.
- The game's location is a place entity "The Proving Ground" made for the test game;
  the merchant stands there (`merchants_here` needs a place), with the scenario's
  `attitude` (`neutral` by default) so haggling can be tested at each attitude
  (designer's call).
- The first set, all on Warhammer Fantasy: two wolves (level 1); a boss (a named foe
  flagged boss); a party of three against a pack of goblins; a shop to haggle and pay
  in (coins plus a bag worth selling); level-up with points to spend; gear with spare
  armour and weapons; camp after a hard fight (hurt party, points waiting).
- A test loads **every** scenario file and builds its game on the in-memory store, so a
  pack change that breaks a scenario fails the gate.

### 5.3 Test games (server)

- A test game is an ordinary game with `GameOptions.sandbox = "<scenario id>"` (`""`
  for a real game; JSONB, stored only when set, so older servers can still read it — the
  plan 9b rule). The id is how a replay finds the earlier test games to delete
  (designer's call).
- `StartScenario.execute(admin, scenario_id) -> GameSummary`:
  1. admin only (`require_admin`), the scenario must exist (else not found);
  2. **delete** the admin's earlier test games for this scenario (the existing
     `DeleteGame` path, without the title check), so a replay starts fresh;
  3. create the game and set it up **in one unit of work** (designer's call:
     `CreateGame`'s body becomes an in-unit-of-work helper both use): title = the
     scenario's title, premise = its summary, a fresh random dice seed; then the party
     (levels, points, hp, equipment, companions), the bag, coins, the place and the
     merchant; a fight scenario also stores the pending fight (`setup_fight` with the
     difficulty `rating` computed the way a real fight's is, then
     `FightService.start`), so connecting shows the fight screen;
  4. audit `start_scenario` with the scenario id.
- **No model, ever, for a test game:**
  - the play socket picks `gm = None` and a test-mode `FightService` for a game whose
    options say sandbox: no tactician (bosses fall back to the enemy policy) and a
    model-free aftermath that stores and sends the existing `plain_summary` of the
    fight's results as the story line (designer's call: today a GM-less fight ends
    silently, so test mode gets this small aftermath);
  - no opening turn runs on connect;
  - free text answers `ErrorMessage(code="gm_off", message="No game master in test
    mode.")`; `/retry` the same;
  - no memory or recap job is ever queued for it (no GM turns).
- Hidden from players' lists: `ListGames` leaves out sandbox games. The admin games
  inspector shows them with a "test" badge (the admin may want to look inside one).

### 5.4 API

- `GET /sandbox/scenarios` (admin) → `list[ScenarioInfo]` (`id`, `title`, `summary`,
  `opens` — one of `fight|shop|gear|levelup|camp`).
- `POST /sandbox/scenarios/{id}` (admin) → `SandboxGame` (`game: GameSummary`,
  `command: str` — the slash command the client sends once connected, `""` for a fight,
  which the server shows on connect; e.g. `"/shop haske"`, `"/levelup hero"`, `"/camp"`).
- Players get 403 (`forbidden`), unknown ids 404. New protocol models → **protocol 1.9**
  (REST only; the WebSocket messages don't change).

### 5.5 The client's test mode

- `taleweaver sandbox` (a new subcommand, listed in `--help` as "test mode: play
  prepared scenarios (admins)").
- It logs in exactly like `taleweaver` (saved server and token, or the login steps).
- A non-admin, or a server older than 1.9: one sentence and exit 1 ("Test mode is for
  admins." on 403 / "This server has no test mode; update it." on 404 from
  `GET /sandbox/scenarios`).
- The scenario list is the inline `choose` widget:

  ```
   Test scenarios
   ❯ Fight · two wolves            level 1 hero, a potion
     Fight · Pack Leader (boss)    a named boss and its pack
     Shop · haggle and pay         120 gold, a bag to sell
     ...
   ↑↓ choose · Enter play · Esc quit
  ```

- Enter starts the scenario and opens the normal play session on the new game; once
  connected, the client sends the scenario's `command` (if any), once — not again
  after a reconnect. After the screen
  closes the player is at the play prompt of the test game: every command works.
- `/quit` returns to the scenario list; Esc on the list quits. The status line shows
  `TEST` so a test game can't be mistaken for a real one.

## 6. Constraints

- The architecture rules stand (layers, confinement, the 650-line module limit).
- No secrets anywhere; tests never call a model (a test asserts a sandbox game makes no
  LLM call even when the server has a GM).
- Finish with the full `uv run pytest -q`.

## 7. Left to the builder

- The exact YAML of each first scenario (balanced so a fight is winnable but not free).
- Module placement inside `application/` (e.g. `application/sandbox.py`) and the client
  (`term/sandbox.py`), within the size limit.
- How the scenario's level is applied to a sheet (set `level` and points directly, or
  use the engine's levelling), as long as the sheet is valid for the engine.
