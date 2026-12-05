# TaleWeaver — design

Date: 2026-11-26 · Status: for owner review

## 1. Intent

TaleWeaver is a hosted tabletop role-playing game with an AI game master. It is the
"done properly" successor to **InfinityRoll** (`~/Documents/projects/InfinityRoll`), a
single-player terminal RPG that was built as a quick proof of concept.

InfinityRoll proved the idea: a model narrates and plays the world, a strict rules engine
decides every uncertain outcome, and the campaign remembers people, places, facts, secrets
and quests. TaleWeaver keeps that idea and rebuilds it as a **server that many terminal
clients connect to over the internet**, so the owner can host games for friends. Friends
play from any PC, need no API key, and keep no game data locally.

TaleWeaver is a **fresh implementation**. InfinityRoll supplies concepts, rules numbers,
and its two content packs (as data). It does not supply code. The owner wants a clean
architecture: good databases, SOLID, DRY, a polished CLI client, and a well-organised GM
"brain".

## 2. Goals, non-goals, anti-goals

**Goals**

- Feature parity with InfinityRoll in the first finished version. Section 9 lists the
  features.
- A server that hosts many games. Each game belongs to exactly one player. Players
  connect over the internet.
- A thin terminal client that feels like Claude Code or Copilot CLI: a scrolling story,
  one input line, slash commands, side panels, and full-screen mechanic screens.
- The GM runs on official models (Anthropic or OpenAI) with the server's own key.
- A web admin panel for packs (import and export), users, games, usage and cost,
  settings, and read-only views of the stored data.
- A clean, enforced architecture: layered packages, ports and adapters, strict typing,
  and tests at every layer.

**Non-goals (for the first finished version)**

- Several players in one game. One game has one player, though that player's party can
  include companions.
- Local models (Ollama or similar).
- Players bringing their own API keys.
- A web or mobile player client. The terminal client is the only player client.
- Migrating InfinityRoll SQLite saves.
- Horizontal scaling across machines. One host runs everything.

**Anti-goals: these would make the project a failure even if it works**

- The model decides an outcome that the rules engine should decide, such as a roll, a
  price, damage, loot or a reward amount. The model picks only a *size* ("small reward",
  "fair fee"), and the engine turns it into numbers (Section 7).
- The client holds game logic or game state that the server doesn't. The server is the
  only authority.
- A player can spend the owner's money without limit.
- A pack edit changes or breaks a running campaign.
- InfinityRoll's code is copied in wholesale, so TaleWeaver ends up a reshuffled
  proof of concept.

## 3. Constraints

- Python 3.12+, managed with uv (a uv workspace).
- Postgres 16+ with pgvector.
- Anthropic and OpenAI SDKs. API keys live only in server environment and secrets. They
  never reach a client and are never stored in the database.
- Deployment: one host running Docker Compose behind HTTPS.
- **Secrets hygiene:** InfinityRoll's `config.yml` files hold real API keys and must
  never be read. When mining InfinityRoll, read only `src/`, `tests/` and `docs/`.

## 4. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | **Python everywhere.** FastAPI server, Textual client, HTMX admin pages served by the same server, and one shared Python protocol package. | One language and toolchain. The protocol is defined once, which is DRY. Textual is strong at rich full-screen views such as the fight and shop screens. Its look differs slightly from Claude Code's. |
| B | Python server plus a TypeScript client built on Ink (what Claude Code and Copilot CLI use). | Exact Claude Code look. Costs two toolchains, protocol code generation, and more work for complex screens. |
| C | TypeScript everywhere. | One language with Ink. The rules engine and content models would have to be rebuilt in a language InfinityRoll never used, and structured-output tooling is weaker than pydantic. |

Rejected outright: **separate microservices** (game, GM, admin, message broker). That
adds moving parts with no benefit at this scale.

The owner picked **A**.

## 5. Decisions made by the owner

- Server plus many CLI clients. One player per game. Play is over the internet.
- Official models (Anthropic or OpenAI). No Ollama.
- The server holds the key, so players play for free.
- Postgres with pgvector.
- The admin panel manages packs (import and export), users and games, and lets the owner
  view the stored data.
- Full InfinityRoll feature parity before the first version counts as done.
- The GM brain is organised as cooperating roles (Section 8). "Orchestration" means the
  brain, not infrastructure.
- Approach A.
- The repo stays **private**. Friends play on **Windows** (as well as Linux), so the
  client must work there.
- The technical "how" is delegated to the builder or designer. Every decision below that
  isn't listed in this section is a **proposal** the owner may still correct.

## 6. Architecture overview

```
 ┌────────────── player PC ──────────────┐        ┌──────────── server host (Docker Compose) ────────────┐
 │  taleweaver (Textual client)          │  HTTPS │  caddy ──► api (FastAPI)  ──┐                        │
 │   story · input · panels · screens    │◄──────►│            REST + WebSocket │                        │
 │   uses: protocol                      │   WSS  │            admin (HTMX)     ├──► postgres + pgvector │
 └───────────────────────────────────────┘        │          worker (jobs) ─────┘                        │
                                                  │            └─► Anthropic / OpenAI                    │
                                                  └──────────────────────────────────────────────────────┘
```

### 6.1 Repository layout: a uv workspace

```
packages/
  protocol/   taleweaver_protocol   wire messages and view models (pydantic); no I/O
  engine/     taleweaver_engine     pure rules: dice, checks, sheets, effects, budget,
                                    combat, levelling, prices, haggling, content models,
                                    pack schema and merge; no I/O, no DB, no LLM
  server/     taleweaver_server     everything server-side (layers below)
  client/     taleweaver_client     the Textual app; depends on protocol only
tools/        pack converter (InfinityRoll → TaleWeaver), fight sim, GM bench
deploy/       compose file, Caddyfile, Dockerfiles
docs/
```

The client depends only on `protocol`. It never imports `engine` or `server`, which keeps
it thin by construction.

### 6.2 Server layers

The server is layered as `domain ← application ← adapters ← entrypoints`. Each layer
imports only the layers to its left. An import-linter contract enforces this in CI.

- **`engine`** (a separate package) is the pure rules. The server's domain uses it.
- **`server.domain`**
  - Game aggregates: game, party, sheets, inventory and purse, entities, facts, threads,
    clock, shops, pending combat.
  - Domain errors.
  - **Ports**, as Protocols: repositories, the unit of work, `LLMClient`, `Embedder`,
    `JobQueue`, `Clock`, `EventSink`.
- **`server.application`**
  - Use cases, one class per use case:
    - games: `StartGame`, `PlayTurn`, `RetryTurn`
    - trade: `OpenShop`, `Haggle`, `Checkout`
    - gear: `Equip`
    - fights: `RunFightStep`
    - levelling: `SpendPoints`
    - camp: `Rest`
    - notes: `AddNote`
    - packs: `ImportPack`, `ExportPack`
    - accounts: `InviteUser` and others
  - The brain (Section 8).
  - Context building and the memory pass.
  - Application code depends only on ports.
- **`server.adapters`**
  - SQLAlchemy repositories and the unit of work
  - Anthropic and OpenAI clients
  - the embedder
  - the Postgres job queue
  - pack zip I/O
- **`server.entrypoints`**
  - the FastAPI app (REST, WebSocket, admin pages)
  - the worker process
  - start-up (migrate, seed packs, bootstrap the admin from env)
- **Composition root:** one module wires adapters into use cases. Use cases take their
  collaborators in the constructor. There are no global singletons or service locators.
  Tests build the same graph with fakes.

### 6.3 Enforced rules (architecture tests)

- Randomness lives only in `engine.dice`. Dice state is saved per game, so rolls and
  fights are reproducible.
- `anthropic` and `openai` are imported only in their adapter modules.
- `sqlalchemy` is imported only in `server.adapters.db` and migrations.
- `fastapi` and `textual` are confined to their entrypoint or client packages.
- Only the inventory and purse services write items and coin.
- The client imports only `taleweaver_protocol` from TaleWeaver code.

## 7. Rules engine and content (`engine`)

**Concepts carried over from InfinityRoll.** These are re-implemented; numbers and
behaviour are taken from InfinityRoll's `rules/` as reference.

- **Attributes:** might, agility, wits, spirit and presence, each 0–10. Skills have ranks
  0–5. Derived stats come from the attributes.
- **Checks:** a d20 test against DC tiers (easy 8, moderate 12, hard 16, very hard 20,
  heroic 24). Outcome bands are critical, success, partial and fail. Opposed checks are
  supported.
- **Effect blocks:** abilities, items and statuses are built from composable effects
  (damage, heal, apply or remove status, modify stat, shield, restore resource, revive,
  escape, timeline shift). Each effect type has one resolver, registered by type, so a
  new effect needs no edits elsewhere.
- **Power budget:** point costs for effects and per-level budgets. These validate pack
  content and GM-generated content.
- **Timeline combat:** a speed-based turn queue in the style of FFX, with actions for
  attack, ability, item, defend and flee. Supporting rules:
  - statuses that stack by refresh, duration or intensity
  - affinities (weak, resist, immune)
  - crits
  - a rule-based policy for ordinary enemies
  - one fight runner that every caller shares
  - an encounter rating (easy, fair, hard, deadly) by simulation
- **Progression:** XP, levels, and attribute, skill and ability points. Levelling is a
  staged plan that applies entirely or not at all.
- **Prices and trade:** power-based prices, consumables at one third, merchants paying
  half, and a haggle with one Persuade roll per merchant per day, its difficulty set by
  the merchant's attitude.
- **Rewards and fees (new in TaleWeaver; designer's call, see Section 18):**
  InfinityRoll let the model name any amount: coin up to 100,000, XP up to 1,000, item
  prices, deal terms and shop markup. TaleWeaver replaces that with **size tiers**. The
  model picks a tier (`trivial`, `small`, `fair`, `large`, `hoard`) and the engine turns
  it into an amount from tables keyed by the party's level. This covers coin rewards,
  fees, bribes, XP awards and reward items, where the engine picks an item of fitting
  power. Item prices always come from `price_of`. Deals and shop prices change only
  through the haggle roll and a merchant's attitude. Shop stock is chosen by the model
  from content ids, but the engine prices it. The tables live in the engine and can be
  overridden in a pack's manifest.
- **Content kinds:** sources (damage types), skills, statuses, abilities, items,
  creatures and archetypes, held in a `Registry`.

**Packs.**

- **Schema:** a fresh, versioned pack schema (`schema_version: 1`) defined as pydantic
  models in `engine`.
- **Structure:** a pack is a manifest plus YAML files for each content kind, plus an
  optional `setting.md`, the prose setting guide for the GM.
- **Layering:** `extends:` lists parent packs and `remove:` drops entries they provide.
  Parents merge first, and an entry with the same id replaces the parent's.
- **Validation:** the merged result is validated as a whole, including references and the
  power budget.
- **Conversion:** a one-off tool (`tools/convert_infinityroll_pack.py`) converts
  InfinityRoll's `warhammer_fantasy` and `witcher` packs into the new schema. They ship
  as the two built-in packs.

## 8. The GM brain

The brain is a **coordinator** that runs each turn through fixed stages. Every model role
is a class implementing a small `Role` interface:

- a name
- a model setting (main or cheap)
- a prompt builder
- a reply schema, or "streamed text"

New roles plug in without the coordinator changing.

### 8.1 The turn pipeline

1. **Decide** (main model, structured reply).
   - **Input:** the player's action and the budgeted context (8.3).
   - **Lookups:** the role may call **read-only lookup tools only**, such as
     `find_content`, `recall` or `look_up_entity`, so ids never have to be in the prompt.
   - **Output:** a `TurnPlan`. It holds:
     - the interpretation of the action
     - a list of typed **operations**, as a discriminated union. Examples:
       - `Check`, `OpposedCheck`
       - `GiveItem`, `TakeItem`, `Pay`, `Charge`
       - `CreateEntity`, `CreateContent` (budget-checked `gen:` content)
       - `UpdateAttitude`, `RevealSecret`
       - `OpenThread`, `ResolveThread`, `UpdateQuest`
       - `MoveParty`, `AdvanceTime`
       - `OpenShop`, `StartCombat`, `Rest`
       - `AddCompanion`, `RemoveCompanion`
     - narration notes for the narrator
   - **Branching:** an operation may depend on the outcome of an earlier `Check`
     ("on success: GiveItem …"). The plan expresses this as outcome-gated operations.
   - **Follow-up round (designer's call, see Section 18):** when outcome gating isn't
     enough, for example when a failed check should send the scene somewhere the plan
     couldn't foresee, the plan sets `follow_up: true`. After Resolve, Decide runs once
     more with the results and returns a second plan. That plan is resolved, and then
     Narrate runs over both. The limit is **two planning rounds per turn**, which keeps
     cost and latency bounded. A follow-up plan cannot request another follow-up.
2. **Resolve** (no model).
   - Each operation is validated and applied through domain services, using the game's
     seeded dice.
   - Invalid operations (unknown id, unaffordable, over budget) are collected as errors.
   - **Repair:** if there are errors, Decide gets **one repair round** with the errors. A
     plan that is still invalid has its invalid operations dropped, and the narrator is
     told.
3. **Narrate** (main model, streamed text).
   - **Input:** the plan, the actual results (rolls, changes), and the context.
   - **Output:** prose streamed to the client as it is written. Dialogue uses a small
     markup that the server parses into typed story blocks, so speakers get their own
     coloured lines. Suggested next moves, when that option is on, come in a fixed
     trailing section that the server parses out.
   - **Constraint:** the narrator cannot change outcomes, because they are already
     settled.
4. **Record.**
   - Plan, results, narration and state changes commit in **one transaction**.
   - Events are emitted to the client.
   - The memory job is enqueued when due.
   - Any non-domain exception rolls the whole turn back, and the player sees an error and
     can retry.

**`/retry`** re-runs only Narrate with the stored plan and results: the same outcomes in
new words.

### 8.2 Other roles

- **Memory keeper** (cheap model, background job). Every few turns it reads the turns
  about to leave the narrator's verbatim window. It returns facts, entities, outdated
  facts, threads and a scene summary as one structured reply, which is applied in its own
  transaction. Each item is validated separately, and invalid ones are dropped and
  logged. After three failures in a row, the player is told that memory is behind.
- **Tactician** (main model, structured). It picks boss moves from the engine's list of
  legal actions, plus an optional battle line. On any failure it falls back to the rule
  policy.
- **Aftermath narrator.** After a fight, it narrates the result: outcome, XP, level-ups
  and loot.
- **Recap.** When a session starts, it writes "Previously:" from the stored summaries.
- **Opening.** For a new game, the first turn builds the world from the premise, the
  pack's setting guide and the archetype.

### 8.3 Context building

`ContextBuilder` assembles each turn's context. It works in sections with **token
budgets**:

- the party and its sheets
- the current place
- the people present and their profiles and attitudes
- active threads and quests
- relevant facts, found by hybrid search (pgvector similarity plus Postgres full-text)
- recent summaries
- the verbatim window of the last turns

Secrets appear only in the GM's view, marked `[secret]`, and never in a player view. The
system prompt (rules, role instructions, pack setting guide) is built once per game
session and kept byte-stable so prompt caching hits. Nothing in the prompt grows with
pack size.

### 8.4 Models, cost and limits

- **The `LLMClient` port.** It is provider-neutral and has two calls:
  - `structured(schema, messages)` produces a pydantic-validated reply, using each
    provider's strict JSON-schema mode.
  - `stream(messages)` streams text.

  The Anthropic and OpenAI adapters implement it.
- **Model settings:** server-wide main and cheap models, editable in the admin panel and
  overridable per game.
- **Metering:** every call goes through a metering decorator that writes a `usage` row:
  user, game, role, model, input, output and cached tokens, and dollars from a price table
  set in the admin panel.
- **Spending limits:** each player has a limit per day and per month, with a server
  default and an override per user. A turn is refused before any model call if the player
  is over their limit. The game is unchanged, and the client shows when the limit resets.

## 9. Feature parity checklist

The first finished version supports everything below. The InfinityRoll README is the
reference for each behaviour.

- **Exploration:**
  - free-text actions
  - rolls shown with success, partial and fail colours
  - change lines for items, coin, XP, quests and leads
  - NPC dialogue lines in each speaker's colour
  - suggested numbered moves, where typing a number picks that move
- **Game options:**
  - narration language
  - suggestions on or off
  - roll frequency (few, normal or many)
  - permadeath (the campaign ends when the hero dies)
  - pack, archetype, hero name and premise at creation
- **Combat:**
  - the timeline fight screen
  - the player picks actions for party members
  - the tactician plays bosses
  - the loot screen after a win
  - the aftermath narration
- **Shops (`/shop [merchant]`):**
  - wares and the bag side by side
  - a basket for buying and selling
  - a comparison card against what someone wears
  - one haggle per merchant per day
  - one payment for the whole basket
- **Gear (`/gear [who]`, `/inventory`):**
  - slots beside the party bag
  - wear, drink or take off
  - switch member
- **Levelling:**
  - `/levelup [who]`
  - `/raise`, `/train`, `/learn <thing> [on who]`
- **Camp (`/camp`):**
  - HP, XP and points
  - shortcuts to gear and level-up
  - rest, where the GM judges whether it's safe
- **Sheets:**
  - `/stats`, `/skills`, `/abilities`, `/sheet [who]`
  - `/party`
- **Knowledge:**
  - `/journal` (quests and leads)
  - `/codex`
  - `/places`
  - `/look <thing>`
  - `/recall <query>`
  - `/find <words>`, which searches notes, codex, memory and log
- **Notes:**
  - `/note`, `/notes`, `/unnote`
  - the GM never sees notes
- **Secrets:** hidden from the journal, codex and searches until they are revealed.
- **Memory:** the "Previously:" recap and the memory keeper.
- **Diagnostics:** `/retry` and `/cost` (this player's spend).
  - `/debug`, showing operations, rolls and tokens, is available only to admins.
- **Packs:** Warhammer Fantasy (the default) and Witcher.

## 10. Data model (Postgres)

**Principles**

- Use relational tables for anything queried, joined or listed, such as entities, facts,
  log lines and usage.
- Use JSONB, validated by pydantic on the way in and out, for bodies that are only ever
  loaded whole, such as character sheets, content entries and a pending fight.
- Every game-owned table has `game_id` with a foreign key and an index.
- Migrations use Alembic.

**Tables**

- **Accounts:** `users` (role player or admin, argon2 hash, limits, disabled flag),
  `invites`, `auth_tokens` (hashed, with expiry).
- **Settings:** `server_settings` (key → JSONB: models, prices, default limits, memory
  cadence).
- **Packs:**
  - `packs`
  - `pack_versions`: immutable, holding the uploaded files, the manifest, a validation
    report and a checksum
  - `pack_entries`: the resolved entries of a version, by kind and id, for admin
    browsing
- **Games:**
  - `games`: owner, title, the frozen pack version, options, status
    (active, ended or archived), created and last-played times
  - `game_content`: the game's own frozen copy of the merged registry, plus `gen:`
    entries created during play
  - `game_state`: dice state, clock, location, turn number, pending fight, per-merchant
    daily haggle state
- **World:**
  - `characters`: party members and NPC sheets, with JSONB sheets
  - `inventory`, `purse`
  - `entities`: people, places, factions, creatures, threads and quests, with a kind,
    status, profile JSONB and a `secret` flag
  - `relations`
  - `facts`: text, subject entity, `secret`, `revealed_at_turn`, `superseded_by`
- **Turns:**
  - `turns`: number, player input, plan JSONB, results JSONB, usage reference
  - `log_lines`: typed story blocks, in order
- **Memory:**
  - `memory_docs`: kind fact, summary or line, text, a `tsvector` column, and a
    `vector(N)` column for embeddings
  - `notes`: the player's own notes
- **Operations:**
  - `usage`
  - `jobs`: a queue table with `FOR UPDATE SKIP LOCKED`, retries and backoff
  - `audit_log`: admin actions

**Concurrency.** Each game runs one turn or screen action at a time, enforced by a
per-game Postgres advisory lock. A second connection to the same game takes over and the
old one is closed.

**Embeddings (designer's call).** An `Embedder` port with a local default (fastembed,
`bge-small`, 384 dimensions) that runs in the worker. It costs nothing and works when the
GM provider is Anthropic, which has no embeddings API. An OpenAI-embeddings adapter is
optional. Facts and summaries are embedded asynchronously after they are written. Search
falls back to full-text until a vector exists.

## 11. Server API

**Transport**

- REST handles accounts, menus and admin actions.
- One WebSocket per open game handles play.
- Both use the message models in `taleweaver_protocol`. These are discriminated unions
  with a `protocol_version`. The server rejects clients whose major version doesn't match
  and tells them to update.

**REST** (prefix `/api/v1`)

- `POST /auth/login`, `POST /auth/logout`, `POST /auth/redeem-invite`
- `GET /packs` (packs available to start a game)
- `GET /games`, `POST /games` (create), `DELETE /games/{id}` (archive)
- `GET /me/usage`

**WebSocket** (`/api/v1/games/{id}/play`)

- **Client → server:**
  - `Action{text}`
  - `Command{name, args}` for slash commands that the server answers with data, such as
    `/journal` or `/recall`
  - `ScreenIntent{screen, intent, payload}`, for example shop add-to-basket, checkout,
    fight action or equip
  - `Resync{after_seq}`
- **Server → client:**
  - `NarrationChunk`
  - `StoryBlock`: narration, dialogue, roll, change or system
  - `TurnDone{suggestions, seq}`
  - `StatusLine`
  - `ScreenState{screen, view}`, a full view model of an open screen
  - `PanelData`
  - `Notice`, for example "remembering…", "memory behind" or "limit reached"
  - `Error`
- **Sequencing:** every persistent block has a `seq`. On reconnect the client sends
  `Resync{after_seq}`.
- **Thin client:** the server computes every number a screen shows, including
  "before → after" previews, basket totals, legal fight actions and the fight timeline.
  The client renders view models and sends intents.

**Admin panel** (`/admin`, server-rendered with Jinja and HTMX, admin role only)

- **Dashboard:** active games, spend today and this month, job queue health.
- **Users:**
  - invite, create, disable, reset password, set limits
  - each user's games and spend
- **Games:**
  - list and filter
  - inspect: state, party sheets, log, turns with plan and results, memory docs, facts
    including secrets, usage
  - archive or delete
  - export as a JSON bundle
- **Packs:**
  - upload a zip, then see the validation report and publish it as a new version
  - export any version as a zip
  - browse entries
  - set the default pack
- **Data browser:** read-only, paginated views of the main tables, scoped by game.
  There is no raw SQL console.
- **Settings:** provider and models, the price table, default limits, memory cadence.
  API keys are shown as "set" or "not set" only.
- **Audit log** of admin actions.

**Auth**

- Invite-only accounts with a username and password (argon2).
- The client receives a long-lived opaque token, stored hashed on the server. The client
  keeps it in its per-user config folder (see Section 12), readable only by that user.
- The admin panel uses a cookie session with CSRF protection.
- The first admin is created from environment variables at start-up.

## 12. Client (`taleweaver_client`, Textual)

> **Superseded in part (2026-11-28):** the screens below are replaced by the inline client,
> `2026-11-28-inline-client-design.md`. Distribution, platforms and credentials still stand.

**Distribution (designer's call, see Section 18).** The repo is private, so friends
don't install from it. **The server hosts the client.**

- Each server build includes the pure-Python wheels of the client (`taleweaver`) and
  of the protocol package it depends on (`taleweaver-protocol`). The server serves them
  as a small package index at `/client/simple/` (the standard "simple" index layout). A
  `/client` page shows the one-line install instructions.
- **Install:** friends install `uv` once, using the official one-line installer for
  Windows or Linux, then run
  `uv tool install taleweaver --index <server>/client/simple/`. Other dependencies, such
  as Textual and httpx, still come from PyPI. The `taleweaver` command opens the app.
- **Update:** when the server reports a protocol mismatch, the client offers
  `taleweaver update`, which reinstalls from the same server. Client and server are
  always released together.
- **Platforms:** Windows (Windows Terminal) and Linux are supported. macOS is expected
  to work but isn't tested. Paths use `platformdirs`, so credentials go to
  `%APPDATA%\taleweaver\` on Windows and `~/.config/taleweaver/` on Linux. Keyboard
  shortcuts must avoid keys that Windows Terminal intercepts.
- **Standalone builds:** a downloadable PyInstaller app per OS is out of scope for the
  first version.

The first run asks for the server URL and either a login or an invite code.

**Screens**

- **Login**
- **Game list:** continue, new or archive.
- **New game wizard:** pack, archetype, name, premise and options.
- **Play:**

```
┌ TaleWeaver · The Drowned Road ─────────────────────── Day 3, dusk ┐
│ Previously: you reached Wendt after the caravan vanished…         │
│                                                                   │
│ ▸ You ask the ferryman about the missing wagons.                  │
│ Old Haske: "Wagons? Took the marsh road. Fools."                  │
│ 🎲 Persuade 14 vs 12 — success                                    │
│ ◆ Lead: the marsh road                                            │
│   1) Take the marsh road  2) Ask about Haske's debts              │
│                                                                   │
├───────────────────────────────────────────────────────────────────┤
│ > _                                                               │
├───────────────────────────────────────────────────────────────────┤
│ Mira the Witch Hunter · HP 18/22 · MP 4/6 · 47 gold               │
└───────────────────────────────────────────────────────────────────┘
```

- **Side panel:** Tab, or Alt+1–8, opens Stats, Skills, Abilities, Gear, Inventory,
  Journal, Codex and Notes. Arrow keys work as in InfinityRoll.
- **Modal screens:** fight, shop, gear and loot, level-up and camp. Each is a Textual
  `Screen` rendering a `ScreenState` view and sending `ScreenIntent`s. Screens never open
  each other: the play screen routes between them, as in InfinityRoll.
- **Slash commands:** handled by one command registry. Each command is a small class with
  a name, help text, an argument parser and a handler, which keeps the set open for
  extension.
- **Reconnect:** the client reconnects automatically and resyncs. Narration that was
  streaming when the connection dropped is replaced by the committed block.

## 13. Background jobs (worker)

- **The queue:** a Postgres `jobs` table polled with `SKIP LOCKED`. Jobs are idempotent
  and keyed per game.
- **Job types:**
  - the memory pass
  - embedding new memory docs
  - the recap, prepared ahead when a game goes idle
  - large pack validation and import
- The worker is the same server package, started with a different entrypoint.

## 14. Quality and testing

- **Tooling:** ruff (lint and format), mypy strict on every package, and import-linter
  contracts (Section 6.3) run as part of the test suite.
- **`engine` tests:** pure unit tests and property tests for dice, checks and combat
  invariants, plus golden fight replays for fixed seeds.
- **Server tests:**
  - use-case tests with in-memory fakes of the ports
  - repository and integration tests against a real Postgres with pgvector, through
    testcontainers
  - brain tests with a scripted fake `LLMClient` that returns recorded plans and
    narration
- **Protocol tests:** round-trip tests, and a contract test that the server's view models
  match what the client renders.
- **Client tests:** Textual's pilot tests against a fake server connection.
- **End-to-end:** a smoke test that runs the Compose stack and plays a scripted game with
  the fake LLM.
- **Windows:** the client and protocol test suites also run on Windows, in GitHub
  Actions on the private repo, with a `windows-latest` runner alongside Linux. The
  server is tested on Linux only.
- **Opt-in live tests:** real Anthropic and OpenAI, gated by an environment variable.
- **GM bench (`tools/bench.py`):** replays fixed scenarios against real models to
  compare quality, cost and latency.

## 15. Deployment

- **`deploy/compose.yml`:** `caddy` (automatic HTTPS), `api`, `worker`, and `postgres`
  (pgvector image, with a named volume).
- **Hosting (designer's call, see Section 18):** where the server will run isn't decided
  yet. The default assumes a host with a public domain and ports 80 and 443 open, where
  Caddy obtains certificates. The HTTPS front is the only part that changes for other
  hosts, so the deploy notes also document two alternatives: a Cloudflare Tunnel for a
  home host behind NAT, or Tailscale if every friend joins the tailnet. Choosing between
  them is a configuration change, not a code change.
- **Secrets:** come from a `.env` file that is never committed: API keys, database URL,
  token secret, bootstrap admin.
- **Start-up:** runs migrations, installs or updates the built-in packs as new versions
  when their checksum changes, and bootstraps the admin.
- **Backups:** a documented `pg_dump` cron in the compose host notes. Game export from
  the admin panel covers single games.

## 16. Suggested build order

Each milestone ends with something runnable and tested. Plans are written one milestone at
a time.

1. **Foundation:**
   - the workspace and tooling
   - architecture tests
   - compose stack with Postgres
   - CI-equivalent test command
2. **Engine:** stats, checks, dice, effects, budget, content models, pack schema and
   merge, prices, progression and levelling, combat with the policy and the sim. Also the
   pack converter, with both packs converted and validated.
3. **Persistence:** the schema and migrations, repositories, the unit of work, pack
   storage and versioning, game creation with a frozen content snapshot.
4. **Accounts and API skeleton:** auth, invites, REST, and the WebSocket with protocol
   v1. A minimal client covering login, game list and a raw play screen.
5. **The brain:**
   - the `LLMClient` adapters, metering and limits
   - the context builder
   - Decide, Resolve, Narrate and Record, with `/retry`
   - the opening turn
   - memory keeper jobs and embeddings
   - the recap
6. **Client play experience:** story rendering, side panels, slash commands, suggestions,
   reconnect and resync.
7. **Mechanic screens:** fight (with tactician and aftermath), loot, shop and haggle,
   gear, level-up, camp.
8. **Admin panel:** dashboard, users, games inspector, packs import and export, data
   browser, settings, audit.
9. **Hardening and release:**
   - an end-to-end smoke test
   - the client wheel served by the server, `taleweaver update`, and the Windows CI
     runner
   - a production compose with HTTPS
   - backups
   - the GM bench
   - a parity check against Section 9

## 17. Left to the builder

- Exact prompt wording for each role, and the dialogue and suggestions markup in
  narration.
- The exact `TurnPlan` operation set and fields. They must cover the Section 9 features
  and InfinityRoll's tool capabilities.
- Token budgets per context section, the verbatim-window size and memory cadence. Start
  from InfinityRoll's values.
- Textual styling and key bindings beyond those named above.
- Library choices within the stack: the HTTP client, the password hashing library, the
  YAML library.
- The numbers in the reward and fee tables. Calibrate them against InfinityRoll's
  economy: 50 starting coin, `COIN_PER_POINT`, and creature drops.

## 18. Calls made by the designer (for the owner to check)

The owner didn't decide these. Each one is a proposal.

1. **Strict amounts.** The model picks a size tier, and the engine sets coin, XP, fees
   and reward items. Prices and deals change only through the haggle roll. This replaces
   InfinityRoll's free amounts, `set_value`, deals at 50–150% and model-set markup
   (Section 7). The alternative was the InfinityRoll style: the model names amounts
   within caps.
2. **Planned turns with at most one follow-up.** Decide plans ahead with outcome-gated
   operations. One extra planning round is allowed when a result needs a real reaction
   (Section 8.1). InfinityRoll instead let the model call tools, see results and act
   again for many rounds.
3. **The server hosts the client wheel** for the private repo, with `taleweaver update`
   (Section 12).
4. **Local embeddings** (fastembed in the worker) instead of a paid embeddings API
   (Section 10).
5. **A job queue in Postgres** instead of Redis (Section 13).
6. **Invite-only accounts** with per-player daily and monthly spending limits
   (Sections 8.4 and 11).
7. **A Caddy and public-domain default** for HTTPS, with documented tunnel alternatives
   (Section 15).
8. **A fresh pack schema** with a converter for the two InfinityRoll packs (Section 7).
