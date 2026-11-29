# Inline client 3: argument suggestions, and the only client — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the `/` dropdown suggests each command's arguments (party members, merchants,
attributes, skills, abilities, what you know, your notes), and plain `taleweaver` is the
inline client: Textual and its screens are gone.

**Architecture:** the server sends a `CommandCatalog` (protocol 1.8, still unreleased on
this branch) to clients that speak 1.8: every command the player may use, with the
values that fit its argument now. It is sent after the welcome and again whenever it
changes after a message is answered. The client's completer and the tab panel's member
list read it. Then the CLI switches over: `taleweaver` runs the launcher; `login` and
`logout` become subcommands; the theme can be saved in the client's settings file; the
`ui/` package, its tests and the Textual dependency are deleted.

**Tech Stack:** prompt_toolkit 3, Rich 15, FastAPI (the play endpoint), the protocol
package.

**Spec:** `docs/superpowers/specs/2026-11-28-inline-client-design.md`.

## Global Constraints

- IC1's and IC2's constraints still hold.
- **Old clients keep working.** Protocol readers reject unknown message types, so the
  server sends `CommandCatalog` only when the client's `Hello.protocol_version` is 1.8 or
  newer. `OLDEST_CLIENT` stays `(1, 6)`.
- The catalogue never carries a secret: only what the player could already see in
  `/help`, `/party`, `/codex` and the screens (no secret entities, no hidden notes of
  the GM).
- `taleweaver login` needs a terminal; `taleweaver logout` works without one. Neither
  prints a token or password.
- After Task 2 nothing in the repository imports `textual`; its confinement row and
  dependency are gone, and `uv lock` no longer lists it for the client.
- Finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Old clients.** A 1.7 client (the Textual one, still installed somewhere) never gets
   a `catalog` message and keeps playing.
2. **Secrets.** A secret entity, a merchant the party hasn't met, or a skill the class
   can't learn never appears in the catalogue.
3. **Typing an argument.** `/sheet o` → `/sheet Odo`; `/train mel` → `/train Melee`;
   `/train Melee on ` → the members; a value with a space completes whole; nothing is
   suggested for free-text commands (`/note`, `/recall`, `/find`).
4. **The switch.** `taleweaver` with no arguments opens the launcher; `--inline` is gone;
   `taleweaver --version`, `ping`, `login`, `logout` behave; a saved theme is used and
   `--theme` overrides it.
5. **Nothing left behind.** No test, import, stylesheet or lock entry for Textual
   remains.

---

### Task 1: The command catalogue and argument suggestions

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py` (`ArgChoice`,
  `CatalogEntry`, `CommandCatalog` in `ServerMessage`), `__init__.py`
- Create: `packages/server/src/taleweaver_server/application/catalog_commands.py`
  (`command_catalog(world, user, registry) -> CommandCatalog`)
- Modify: `application/commands.py` (`CommandRegistry.catalog(world, user)`),
  `entrypoints/api/play.py` (send it to ≥1.8 clients after the welcome and when it
  changes after an answer)
- Modify: `packages/client/src/taleweaver_client/term/prompt.py` (argument completion),
  `term/play.py` (the catalogue replaces the quiet `/help` and the `/party` member parse),
  `term/panel.py`
- Test: `packages/protocol/tests/test_play_messages.py` (or the existing messages test),
  `packages/server/tests/test_catalog.py`, `packages/server/tests/test_api_play.py` (or
  where the play socket is tested), `packages/client/tests/test_term_prompt.py`,
  `test_term_play.py`, `test_term_panel.py`

**Interfaces:**
- Produces:
  - `ArgChoice(value: str, note: str = "")`
  - `CatalogEntry(name: str, aliases: list[str] = [], usage: str, help: str, choices:
    list[ArgChoice] = [], on_who: bool = False)` (`on_who`: after the argument, ` on `
    takes a member)
  - `CommandCatalog(type="catalog", commands: list[CatalogEntry], members: list[str])`
    (`members`: the living party's names, the hero first)
  - Argument kinds (server): member → sheet, stats, skills, abilities, worn, gear,
    levelup; merchant → shop (merchants present and met); attribute → raise (notes: the
    value); skill → train (the class's skills, notes: the rank); ability → learn
    (learnable now, notes: the cost); known → codex, look (codex entries known, not
    secret); note → unnote (numbers, notes: the note's start). Free text: note, recall,
    find. `/help`, `/retry`, and the client's `/quit`, `/clear` are entries with no
    choices.
  - Client: `PlayPrompt.set_catalog(catalog: CommandCatalog)` replaces `set_commands`;
    the completer completes `/name` from the entries (and aliases), then the argument
    from `choices` (prefix match, case-insensitive, values with spaces whole), then the
    member after ` on ` when `on_who`.

- [ ] **Step 1: Write the failing tests:**
  - protocol: `test_catalog_round_trips` (and an unknown-type reader still rejects
    unknown types)
  - server `test_catalog.py`: `test_member_commands_list_the_living_party`,
    `test_spend_commands_list_what_can_be_raised_trained_or_learned`,
    `test_shop_lists_merchants_present_and_met`,
    `test_codex_and_look_never_list_secrets`, `test_unnote_lists_note_numbers`,
    `test_admin_only_commands_only_for_admins`
  - server play socket: `test_a_1_8_client_gets_the_catalogue_after_the_welcome`,
    `test_the_catalogue_is_sent_again_only_when_it_changes`,
    `test_a_1_7_client_never_gets_a_catalogue`
  - client: `test_arguments_complete_from_the_catalogue` (`/sheet o` → `/sheet Odo`),
    `test_on_who_completes_members`, `test_free_text_commands_suggest_nothing`,
    `test_values_with_spaces_complete_whole`, `test_play_uses_the_catalogue` (no quiet
    `/help` sent to a 1.8 server; `/help` still prints its card),
    `test_panel_members_come_from_the_catalogue`
- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement.** The server remembers the last catalogue sent per connection
  and sends a new one only when it differs.
- [ ] **Step 4: Run the whole gate** → PASS.
- [ ] **Step 5: Commit** `feat: the command catalogue — argument suggestions in the inline client`

---

### Task 2: The switch — one client

**Files:**
- Modify: `packages/client/src/taleweaver_client/cli.py` (`taleweaver` runs the launcher;
  `--inline` removed; `login [server]`, `logout`; `--theme`, `--no-color` kept),
  `config.py` (`ClientSettings` with `theme`, saved beside the credentials as
  `settings.json`), `term/app.py` (`run_login`), `term/launcher.py` (a `login_only`
  mode), `pyproject.toml` (drop `textual`), `tests/confinement.py` (drop the row),
  the spec's Section 12 note and the client's README/usage text if any
- Delete: `packages/client/src/taleweaver_client/ui/` (all of it, `app.tcss` included),
  `services.py`'s Textual-only pieces if any, and the Textual tests
  (`test_ui_flow.py`, `test_play_screen.py`, `test_fight_screen.py`,
  `test_shop_screen.py`, `test_gear_screen.py`, `test_levelup_screen.py`,
  `test_side_panel.py`, `test_status.py`, `test_story.py` where they test `ui/`)
- Test: `packages/client/tests/test_cli.py`, `test_config.py`, `test_term_launcher.py`,
  `tests/test_tooling.py` (or a new workspace test: nothing imports `textual`)

**Interfaces:**
- Produces: `ClientSettings(theme: Literal["dark", "light"] | None = None)` with
  `SettingsStore(path).load() / save()`; `taleweaver --theme light --save-theme` is not
  added (YAGNI): the launcher's games list gains a `t` key that toggles and saves the
  theme. `run_login(theme, server: str | None) -> int`.

- [ ] **Step 1: Write the failing tests:**
  - `test_no_arguments_runs_the_launcher` (replaces `test_no_arguments_runs_the_app`),
    `test_inline_flag_is_gone`, `test_login_needs_a_terminal`,
    `test_login_with_a_server_replaces_the_saved_one`, `test_logout_forgets_the_token`
    (no terminal needed; prints `Logged out.`), `test_saved_theme_is_used_and_the_flag_wins`
  - `test_t_on_the_games_list_toggles_and_saves_the_theme`
  - `test_nothing_imports_textual` (scans every package's sources and tests)
- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement**, then delete `ui/` and the Textual tests, drop the dependency
  (`uv remove --package taleweaver textual`) and the confinement row.
- [ ] **Step 4: Run the whole gate** → PASS.
- [ ] **Step 5: Commit** `feat(client)!: the inline client is the client; Textual is gone`

---

## Settled here

- **1.8 is extended, not bumped.** Protocol 1.8 has not been released (this branch is
  merged once, at the end), so `CommandCatalog` joins `StoryBlock.turn` in 1.8.
- **The theme toggle lives on the games list** (`t`), saved in `settings.json`; the
  flags still override it for one run. No separate settings command.
- **The IC1/IC2 deferred minors stay deferred**; they are listed for the owner at the
  merge.
