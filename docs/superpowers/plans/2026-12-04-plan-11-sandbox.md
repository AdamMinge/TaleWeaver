# Plan 11: test mode (sandbox scenarios) and one name per command

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `taleweaver sandbox` lets an admin pick a prepared scenario (a fight, a shop,
level-up, gear, camp) and play it on the real server rules with no GM; and every command
has one name.

**Architecture:** scenarios are YAML files the server reads through an adapter; a use
case builds a fresh test game (`GameOptions.sandbox = <scenario id>`) in one unit of
work; the play socket gives test games no GM and a model-free aftermath; two admin REST
endpoints (protocol 1.9) list and start scenarios; the client's `sandbox` subcommand is a
launcher mode that lists scenarios and opens the normal play session.

**Tech Stack:** the workspace as is.

**Spec:** `docs/superpowers/specs/2026-12-04-sandbox-and-single-names-design.md` (the
authority for this plan); `2026-11-26-taleweaver-design.md` for the rest.

## Global Constraints

- Command names: `/inventory` and `/quit` only; `/inv`, `/q`, `/exit` are unknown
  (`unknown command: /inv — /help lists them`, the existing text).
- `CatalogEntry.aliases` stays on the wire, always `[]`.
- No LLM call of any kind for a test game (the local embedder behind `/recall` may run).
- Test-mode texts: `No game master in test mode.` (free text and `/retry`, code
  `gm_off`); `Test mode is for admins.` (client, on 403); `This server has no test mode;
  update it.` (client, on 404).
- Scenario state is exact: the scenario's bag and coins replace the class's; equipment is
  the class's unless given.
- Test games: `GameOptions.sandbox: str = ""` (stored only when set); hidden from
  `ListGames`; a "test" badge in the admin games inspector.
- Protocol 1.9: `ScenarioInfo`, `SandboxGame`, `GameSummary.sandbox: bool = False`.
- The 650-line module limit; `yaml` only where `tests/confinement.py` allows (add a row).
- Finish every task with the full `uv run pytest -q`, printing the FAILED lines.

## Review Focus

1. **A test game never reaches a model:** connecting, free text, `/retry`, a fight with a
   boss, the fight's end — none calls the LLM, even on a server with a GM.
2. **Replay starts fresh:** starting a scenario twice leaves exactly one test game for it
   (and none of another scenario is touched).
3. **Players can't reach test mode:** both endpoints are 403 for players; their game
   lists never show test games.
4. **Old aliases are errors, not silent:** `/inv`, `/q`, `/exit` say unknown command.
5. **Every scenario builds** against the current built-in packs (a pack change that
   breaks one fails the gate).

---

### Task 1: One name per command

**Files:** `application/command_base.py`, `application/commands.py`, every command class
with `aliases` (`trade.py`, `gear.py`, `levelup.py`), `application/catalog_commands.py`;
client `commands.py`, `term/prompt.py`; tests `test_commands.py`, `test_catalog.py`,
client `test_term_prompt.py` / `test_commands.py`

- [ ] **Step 1: failing tests:**
  - `test_commands_have_one_name`: `/inv` gives the error
    `unknown command: /inv — /help lists them`; `/inventory` gives the inventory panel;
    `test_aliases_and_case` becomes `test_case_doesnt_matter` (`/INVENTORY`, `/Party`).
  - `test_the_catalogue_lists_no_aliases`: every `CatalogEntry.aliases == []`.
  - client: `test_quit_has_one_name`: `/quit` is local; `/q` and `/exit` are not local
    commands (they go to the server like any other).
- [ ] **Step 2: run** → FAIL. **Step 3: implement:** remove `aliases` from the `Command`
  protocol and every command; the registry indexes `c.name` only; the catalogue sends
  `aliases=[]`; the client's `LocalCommand` loses `aliases`; suggestions show one name.
- [ ] **Step 4: gate** → PASS. **Step 5: commit** `feat: one name per command`

### Task 2: Scenarios as files

**Files:**
- Create: `application/sandbox.py` (the `Scenario` model and the `ScenarioSource` port use),
  `domain/ports.py` (`ScenarioSource`), `adapters/sandbox/files.py` (`FileScenarios`),
  `taleweaver_server/sandbox_scenarios/*.yaml` (the first set), `tests/confinement.py`
  (row: `yaml` also in `taleweaver_server.adapters.sandbox`)
- Test: `packages/server/tests/test_scenarios.py`

**Interfaces:**
- Produces (strict pydantic, `extra="forbid"`, in `application/sandbox.py`):
  ```python
  class Member(BaseModel): archetype: str; name: str; level: int = 1
      attribute_points: int = 0; skill_points: int = 0; ability_picks: int = 0
      hp: int | None = None; equipment: dict[str, str] | None = None
  class Companion(Member): id: str
  class Merchant(BaseModel): id: str; name: str; attitude: Attitude = Attitude.NEUTRAL
      stock: dict[str, int]
  class Foe(BaseModel): creature: str; name: str = ""; boss: bool = False
  class FightOpens(BaseModel): foes: list[Foe]; can_flee: bool = True
  class Opens(BaseModel):  # exactly one set
      fight: FightOpens | None = None; shop: str = ""; gear: str = ""
      levelup: str = ""; camp: bool = False
      @property def kind(self) -> Literal["fight", "shop", "gear", "levelup", "camp"]
      @property def command(self) -> str   # "" | "/shop haske" | "/gear hero" | "/levelup hero" | "/camp"
  class Scenario(BaseModel): id: str; title: str; summary: str; pack: str
      hero: Member; companions: list[Companion] = []; inventory: dict[str, int] = {}
      coins: int = 0; merchant: Merchant | None = None; opens: Opens
  ```
- Port: `class ScenarioSource(Protocol): def all(self) -> list[Scenario]; def get(self, id: str) -> Scenario | None`
- Adapter: `FileScenarios(folder: Path)`; the id is the file stem; a bad file raises at
  start-up with its file name (fail fast: the scenarios ship with the server).
- `SCENARIOS_DIR = Path(taleweaver_server.__file__).parent / "sandbox_scenarios"`.

- [ ] **Step 1: failing tests:** `test_scenarios_load_sorted_by_id`,
  `test_a_scenario_opens_exactly_one_thing` (zero or two set → ValidationError),
  `test_an_unknown_key_is_refused_with_the_file_name`, `test_opens_command`
  (fight → `""`, shop `haske` → `"/shop haske"`, camp → `"/camp"`).
- [ ] **Step 2: run** → FAIL. **Step 3: implement**, and write the first set (design
  §5.2): `fight_two_wolves`, `fight_boss`, `fight_party_of_three`, `shop_haggle`,
  `levelup_points`, `gear_swap`, `camp_after_a_fight` — Warhammer Fantasy ids only.
- [ ] **Step 4: gate** → PASS. **Step 5: commit** `feat(server): scenarios as files`

### Task 3: Starting a scenario builds a fresh test game

**Files:** `domain/models.py` (`GameOptions.sandbox: str = ""`), `application/games.py`
(`create_game_in(uow, new, clock, seed) -> UUID`, used by `CreateGame` and the sandbox;
`ListGames` skips sandbox games), `application/sandbox.py` (`ListScenarios`,
`StartScenario`), `entrypoints/wiring.py`, admin `templates/games.html` and `game.html`
(a "test" badge); tests `test_sandbox_start.py`, `test_admin_web.py`

**Interfaces:**
- `ListScenarios(source).execute(admin) -> list[Scenario]` (admin only).
- `StartScenario(uow_factory, clock, seed_source, source).execute(admin, scenario_id) -> UUID`:
  admin only; unknown id → `NotFoundError("scenario", id)`; in **one** unit of work:
  delete the admin's games whose `options.sandbox == scenario_id`; `create_game_in` with
  `options=GameOptions(sandbox=scenario_id, suggestions=False)`; replace the bag and
  coins; apply each member (level, points, hp, equipment when given) via
  `uow.party.save`; add companions (party + a PERSON entity with the sheet, as
  `test_fight.add_companion` does); add the place `proving-ground` ("The Proving
  Ground") and set `state.location_id` to it; add the merchant (PERSON, `place_id`,
  `attitude`, `shop`); for a fight, `setup_fight` with the rating computed as
  `brain/resolve.py` does (`rate(...)` on a dice draw), then the test-mode
  `FightService.start`; audit `start_scenario` (target: scenario id).

- [ ] **Step 1: failing tests:**
  - `test_every_scenario_builds` (parametrized over `FileScenarios(SCENARIOS_DIR).all()`,
    the built-in packs published): the game exists, `sandbox == id`, the bag equals the
    scenario's inventory, coins equal, the hero's level and points equal; a fight scenario
    has a pending fight with that many foes and a non-empty rating; a shop scenario's
    merchant is found by `merchants_here`.
  - `test_starting_again_replaces_only_that_scenarios_game` (two starts of A and one of
    B leave one A and one B).
  - `test_players_cannot_start_or_list` (ForbiddenError).
  - `test_test_games_are_hidden_from_game_lists` (`ListGames` leaves them out).
  - admin web: `test_the_games_inspector_marks_test_games` (badge text `test`).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(server): starting a scenario builds a fresh test game`

### Task 4: No GM for test games

**Files:** `application/brain/fight_story.py` (`plain_aftermath(uow_factory, clock) ->
Aftermath`: stores `result_lines` + `plain_summary` as a "fight" turn, no model —
`narrate_aftermath` with `llm=None` takes the summary path), `entrypoints/wiring.py`
(`Services.sandbox_fights: FightService` with no tactician and `plain_aftermath`),
`entrypoints/api/play.py` (a test game: `gm = None`, `fights = sandbox_fights`, no
opening, free text and `/retry` → `ErrorMessage(code="gm_off", message="No game master
in test mode.")`); tests `test_play_ws.py`, `test_fight.py`

- [ ] **Step 1: failing tests:**
  - `test_a_test_game_never_calls_the_model` (a memory app **with** a scripted GM; start
    `fight_boss`; connect; play the fight to its end through intents; send free text and
    `/retry`): the scripted LLM has **no** calls; the replies are the fight screens, a
    `gm_off` error with the exact text twice, and the story ends with the plain summary
    (`Victory.` or `Defeat.` …).
  - `test_plain_aftermath_records_a_fight_turn` (turn kind `fight`, the summary text).
  - `test_connecting_to_a_shop_scenario_runs_no_opening` (no story, no LLM call).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(server): test games have no game master`

### Task 5: The sandbox API (protocol 1.9)

**Files:** protocol `games.py` (`ScenarioInfo`, `SandboxGame`, `GameSummary.sandbox`),
`version.py` (`"1.9"`), `__init__.py`; server `entrypoints/api/sandbox.py` (router),
`app.py` (include it), `ListGames`/game summaries fill `sandbox`; tests
`test_api_sandbox.py`, protocol `test_messages.py`

**Interfaces:**
- `ScenarioInfo(id: str, title: str, summary: str, opens: Literal["fight","shop","gear","levelup","camp"])`
- `SandboxGame(game: GameSummary, command: str)`
- `GET /sandbox/scenarios` → `list[ScenarioInfo]`; `POST /sandbox/scenarios/{id}` → 201
  `SandboxGame`. Errors use the existing format (403 `forbidden`, 404 `not_found`).

- [ ] **Step 1: failing tests:** `test_admin_lists_and_starts_a_scenario` (the game is
  `sandbox: true`, `command` matches the scenario), `test_players_get_403`,
  `test_an_unknown_scenario_is_404`, protocol `test_sandbox_models_round_trip`
  (and a 1.8 reader ignores `GameSummary.sandbox`).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat: the sandbox API (protocol 1.9)`

### Task 6: `taleweaver sandbox`

**Files:** client `cli.py` (subcommand `sandbox`, help "test mode: play prepared
scenarios (admins)"), `api.py` (`scenarios()`, `start_scenario(id)`), `term/app.py`
(`run_sandbox(theme)`), `term/launcher.py` (`Launcher(..., sandbox=True)`: after sign-in,
`_scenarios()` instead of `_games()`), `term/play.py` (`run(game, first_command="")`:
sent once, after the first status line; the status line title shows `TEST` when
`game.sandbox`); tests `test_cli.py`, `test_term_launcher.py`, `test_term_play.py`,
workspace `tests/test_client_server.py`

**Interfaces:**
- `PlayRunner = Callable[[GameSummary, str], Awaitable[None]]` (game, first command).
- The scenario list: `choose(io, "Test scenarios", [Option(s.title, s.summary) ...])`;
  Enter starts and plays; when play returns, the list again; Esc exits.
- 403 → `Test mode is for admins.`, exit 1; 404 → `This server has no test mode; update
  it.`, exit 1.

- [ ] **Step 1: failing tests:**
  - launcher: `test_sandbox_lists_scenarios_and_plays_the_chosen_one` (ScriptedUi picks
    the second; the play runner gets that game and its command; Esc after returns);
    `test_sandbox_as_a_player_says_admins_only`; `test_sandbox_on_an_old_server`.
  - play: `test_the_first_command_is_sent_once_after_connecting` (a reconnect doesn't
    resend); `test_a_test_game_says_test_in_the_status_line`.
  - cli: `test_sandbox_subcommand_runs_test_mode`.
  - workspace e2e: `test_the_inline_client_plays_a_shop_scenario` (memory app with a
    scripted GM; admin; `shop_haggle`; the shop screen opens; Esc; `/quit`; the LLM has
    no calls).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): taleweaver sandbox, the test mode`

## Settled here

- **Scenario I/O is an adapter** (`adapters/sandbox`), the model is application code:
  the use cases stay testable with an in-memory source.
- **Test games are deleted by scenario id, not by title** (the design's call).
- **No migration:** `sandbox` lives in the options JSONB.
