# Plan 4a: Accounts and the Server API — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A player can reach a running server, get an account and use a game over HTTP
and WebSocket:
- **Accounts:** invite-only, with an argon2 password login, a throttle on failed logins,
  long-lived opaque tokens stored hashed, and the first admin bootstrapped from the
  environment.
- **The REST API:** auth, packs and archetypes, and games (list, create, archive), with
  one error format.
- **The play WebSocket:** a `Hello` handshake that checks the protocol version, one live
  connection per game (a new one takes over), panel commands (`party`, `inventory`,
  `sheet`, `help`), and a placeholder reply to free-text actions until the GM brain
  arrives (Plan 5).

**Architecture:** This is milestone 4 of the spec (§16), split in two. Plan 4b builds the
Textual client on top of this.

- **Wire types:** every message is a pydantic model in `taleweaver_protocol`, used by the
  server now and the client in Plan 4b.
- **Application layer:** use cases in `application/accounts.py`,
  `application/catalog.py`, `application/games.py` and `application/play.py`.
  `application/views.py` builds protocol view models from a `GameWorld`. The application
  layer may import `taleweaver_protocol`, so view models are defined once (DRY).
- **Infrastructure behind ports:** password hashing (`PasswordHasher`, with an argon2
  adapter) and token hashing (HMAC-SHA256 keyed by the existing `token_secret` setting).
- **Composition root:** `entrypoints/wiring.py` builds one `Services` object, stored on
  `app.state.services`.
- **Tests:** API and WebSocket tests run on `Services` built over the in-memory fakes,
  with no Docker. One end-to-end test runs the same flow on Postgres.

**Tech Stack:** FastAPI (REST plus WebSocket), Starlette `TestClient` for WebSocket
tests, httpx `ASGITransport` for REST tests, `argon2-cffi`, Alembic, pydantic 2.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`: §11 (transport,
REST, WebSocket, auth), §10 (one connection per game), §6.2 (composition root) and
§18 #6 (invite-only).

## Global Constraints

- **Protocol:**
  - `PROTOCOL_VERSION` stays `"1.0"`.
  - Every REST body and WebSocket frame is a `taleweaver_protocol` model.
  - WebSocket frames are JSON text. The message unions are discriminated by a `type`
    field.
- **Secrets:**
  - Passwords are hashed with argon2 (`argon2-cffi`, default parameters).
  - Tokens are 32 random bytes (`secrets.token_urlsafe(32)`), and only
    `HMAC-SHA256(token_secret, token)` (hex) is stored.
  - Invite codes are 16 random bytes (`secrets.token_urlsafe(16)`) and stored the same
    way.
  - No raw token, code or password is ever logged, stored or put in an error message.
- **Account rules:**
  - Usernames match `^[A-Za-z0-9_.-]{3,32}$` and are unique case-insensitively.
  - Passwords are 10–200 characters.
  - Tokens expire 180 days after their last use.
  - Invites expire 7 days after they are created and can be used once.
- **Throttle:** 5 failed logins for one username within 15 minutes block further tries for
  that username until the window passes (429). This is in-memory, because the server runs
  as one process (spec §15).
- **Errors:** `ErrorResponse(code, message, details=[])` everywhere. The mapping from
  exception to HTTP status is defined in **one** place (Task 4).
- **Authorization:** only a game's owner can see it, and anyone else gets 404, never 403,
  so existence isn't leaked. Admin endpoints need `role == admin`.
- **Close codes** (WebSocket, constants in the protocol):
  - `CLOSE_REPLACED = 4001`
  - `CLOSE_UNAUTHORIZED = 4003`
  - `CLOSE_NOT_FOUND = 4004`
  - `CLOSE_INCOMPATIBLE = 4009`
  - `CLOSE_BAD_HANDSHAKE = 4000`
- **Gates:** the full suite `uv run pytest -q` stays green, and every task's completion
  run is the full suite.
- **Commit messages** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Guessing passwords over the internet:** after 5 failures for one username the API
   answers 429 without checking the password, until the window passes. The response
   for a wrong password and for an unknown username is identical: same status, same
   body (Task 3).
2. **A stolen database:** tokens and invite codes in the database can't be used. Only
   HMACs are stored, and a token that is stored but not presented fails (Tasks 2 and 3).
3. **Opening the same game in two terminals:** the first connection gets a `Notice` and
   is closed with 4001. The second works (Task 5).
4. **An old or new client:** a `Hello` with protocol `2.0` gets an `ErrorMessage` and a
   close with 4009. A first frame that isn't a valid `Hello` closes with 4000. Garbage
   frames later get an `ErrorMessage` and the connection stays open (Task 5).
5. **Another player's game id:** REST and WebSocket both answer "not found", never
   "forbidden", for a game the caller doesn't own. Archived games disappear from the
   list and can't be played (Tasks 4 and 5).

---

## File Structure

```
packages/protocol/src/taleweaver_protocol/
  errors.py   ErrorResponse
  auth.py     LoginRequest, RedeemInviteRequest, UserInfo, TokenResponse, InviteRequest, InviteResponse
  catalog.py  PackInfo, ArchetypeInfo
  games.py    GameOptionsInfo, NewGameRequest, GameSummary, CreatedResponse
  play.py     Hello, Action, Command, ClientMessage; Welcome, StoryBlock, TurnDone, Panel, Notice,
              ErrorMessage, ServerMessage; parse_client_message, parse_server_message; CLOSE_* codes
packages/server/src/taleweaver_server/
  config.py                 + admin_username, admin_password (prod guard)
  domain/models.py          + AuthToken, Invite
  domain/errors.py          + UnauthorizedError, ForbiddenError, TooManyAttemptsError
  domain/ports.py           + TokenRepository, InviteRepository, PasswordHasher; UnitOfWork.tokens/.invites
  adapters/db/tables.py, repositories.py, unit_of_work.py   + auth_tokens, invites
  adapters/db/migrations/versions/0003_accounts.py
  adapters/security.py      Argon2Hasher
  application/accounts.py   TokenCodec, LoginThrottle, Login, Logout, Authenticate, CreateInvite,
                            RedeemInvite, BootstrapAdmin
  application/catalog.py    ListPacks, ListArchetypes
  application/games.py      + ListGames, ArchiveGame; LoadGameWorld takes the game lock
  application/views.py      game_summary, party_panel, inventory_panel, sheet_panel, help_panel
  application/play.py       PlayCommands
  entrypoints/wiring.py     Services, build_services(settings, uow_factory, hasher)
  entrypoints/api/errors.py install_error_handlers(app)
  entrypoints/api/auth.py   current_user dependency + /auth, /me, /invites routes
  entrypoints/api/catalog.py, games.py, play.py
  entrypoints/api/sessions.py PlaySessions (one live connection per game)
  entrypoints/api/app.py    create_app(settings, engine, services)
packages/server/tests/  fakes.py (+ tokens, invites, PlainHasher), api_helpers.py,
  test_accounts.py, test_api_auth.py, test_api_games.py, test_play_ws.py, test_api_e2e.py
packages/protocol/tests/test_messages.py
```

---

### Task 1: Protocol messages

**Files:** create `protocol/{errors,auth,catalog,games,play}.py`, re-export them from
`taleweaver_protocol/__init__.py`, and test in `packages/protocol/tests/test_messages.py`.

**Interfaces (Produces):** frozen pydantic models with `extra="forbid"`.

- **Errors:** `ErrorResponse(code: str, message: str, details: list[str] = [])`.
- **Auth models:**
  - `LoginRequest(username, password)`
  - `RedeemInviteRequest(code, username, password)`
  - `UserInfo(id: UUID, username: str, role: Literal["player","admin"])`
  - `TokenResponse(token: str, user: UserInfo)`
  - `InviteRequest(role: Literal["player","admin"] = "player")`
  - `InviteResponse(code: str, expires_at: datetime)`
- **Catalog:**
  - `PackInfo(pack_id, name, description, builtin: bool, revision: int)`
  - `ArchetypeInfo(id, name, attributes: dict[str,int], skills: dict[str,int], abilities: list[str])`
- **Games:**
  - `GameOptionsInfo(narration_language="English", suggestions=True, rolls: Literal["few","normal","many"]="normal", permadeath=False)`
  - `NewGameRequest(pack_id, archetype_id, hero_name, title, premise="", options=GameOptionsInfo())`
  - `GameSummary(id: UUID, title, pack_id, hero_name, hero_level: int, last_played_at: datetime, status: Literal["active","ended","archived"])`
  - `CreatedResponse(id: UUID)`
- **Play, client → server:**
  - `Hello(type: Literal["hello"], protocol_version: str, after_seq: int = 0)`
  - `Action(type: Literal["action"], text: str 1..2000, stripped)`
  - `Command(type: Literal["command"], name: str, args: list[str] = [])`
  - `ClientMessage = Annotated[Hello | Action | Command, Field(discriminator="type")]`
- **Play, server → client:**
  - `Welcome(type="welcome", game: GameSummary, currency: str)`
  - `StoryBlock(type="story", seq: int | None, kind: Literal["narration","dialogue","roll","change","system","player"], text: str, speaker: str | None = None)`.
    `seq` is None for a block that isn't stored yet.
  - `TurnDone(type="turn_done", suggestions: list[str] = [])`
  - `Panel(type="panel", panel: str, title: str, rows: list[tuple[str, str]])`
  - `Notice(type="notice", text)`
  - `ErrorMessage(type="error", code, message)`
  - `ServerMessage` is their discriminated union.
- **Parsers:** `parse_client_message(raw: str | bytes) -> ClientMessage` and
  `parse_server_message(raw) -> ServerMessage` raise pydantic `ValidationError`.
- **The `CLOSE_*` constants** listed in Global Constraints.

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_client_messages_round_trip_by_type`:** each message `model_dump_json()`, then
  `parse_client_message`, gives an equal object.
- **`test_server_messages_round_trip_by_type`**
- **`test_unknown_type_and_extra_fields_are_rejected`**
- **`test_action_text_is_stripped_and_bounded`:** blank text and text over 2000
  characters are rejected.
- **`test_panel_rows_survive_json`:** tuples become lists in JSON and come back as tuples.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(protocol): auth, catalog, games and play messages for protocol 1.0`

---

### Task 2: Storing accounts: tokens and invites

**Files:**
- Modify `domain/{models,ports}.py`, `adapters/db/{tables,repositories,unit_of_work}.py`
  and `tests/fakes.py`.
- Create `migrations/versions/0003_accounts.py`.
- Tests: extend `test_repository_contract.py`.

**Interfaces:**
- **`AuthToken(id: UUID, user_id: UUID, token_hash: str, created_at, last_used_at)`**
- **`Invite(id: UUID, code_hash: str, role: UserRole, created_by: UUID, created_at, expires_at, used_by: UUID | None = None, used_at: datetime | None = None)`**
- **`TokenRepository`:**
  - `add(token)`
  - `by_hash(token_hash) -> AuthToken | None`
  - `touch(id, at)`
  - `delete(id)`
  - `delete_for_user(user_id)`
- **`InviteRepository`:**
  - `add(invite)`
  - `by_hash(code_hash) -> Invite | None`
  - `mark_used(id, user_id, at)`. If the invite is already used, it raises
    `DomainError("invite already used")`.
- **`UnitOfWork`** gains read-only `tokens` and `invites` properties.
- **Tables (migration `0003`, revises `0002`):**
  - `auth_tokens`:
    - `id` uuid primary key
    - `user_id`, a foreign key to `users` with cascade, indexed
    - `token_hash` text, unique
    - `created_at`, `last_used_at` timestamptz
  - `invites`:
    - `id` uuid primary key
    - `code_hash` text, unique
    - `role` text, checked
    - `created_by`, a foreign key to `users`
    - `created_at`, `expires_at` timestamptz
    - `used_by`, a nullable foreign key to `users`
    - `used_at` timestamptz, nullable
- **The SQL `mark_used`** is an `UPDATE … WHERE id = :id AND used_by IS NULL`. Zero rows
  updated means `DomainError("invite already used")`, which makes it safe when two people
  race for one invite.

- [ ] **Step 1: Write the failing contract tests**

These run on both backends:
- **`test_tokens_round_trip_touch_and_delete`**
- **`test_deleting_a_users_tokens`**
- **`test_invites_round_trip_and_single_use`:** marking an invite used twice raises
  "invite already used".

The schema test's table set gains `auth_tokens` and `invites`.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes, including the metadata-vs-migration diff.

- [ ] **Step 3: Commit:** `feat(db): auth tokens and single-use invites`

---

### Task 3: Account use cases

**Files:**
- Create `adapters/security.py` and `application/accounts.py`.
- Modify `config.py`, `domain/errors.py`, `domain/ports.py`, `entrypoints/bootstrap.py`,
  `entrypoints/serve.py`, `tests/fakes.py` (add `PlainHasher`) and `.env.example`.
- Tests: `test_accounts.py`, plus `test_config.py` cases.

**Interfaces:**
- **Errors:** `UnauthorizedError(DomainError)`, `ForbiddenError(DomainError)` and
  `TooManyAttemptsError(DomainError)`.
- **`PasswordHasher` (port):** `hash(password) -> str` and
  `verify(stored, password) -> bool`. `Argon2Hasher` uses `argon2.PasswordHasher`, and
  `verify` returns False on a mismatch instead of raising.
- **`TokenCodec(secret: bytes)`:**
  - `new() -> tuple[str, str]` returns the raw value and its hash.
  - `digest(raw) -> str` is the HMAC-SHA256 hex.
  - It is used for both tokens and invite codes.
- **`LoginThrottle(clock, max_failures=5, window=timedelta(minutes=15))`:**
  - `check(username)` raises `TooManyAttemptsError("too many failed logins; try again later")`.
  - `failed(username)`
  - `succeeded(username)`, which clears the failures
  - usernames are keyed lower-case
- **Use cases:** each takes `(uow_factory, …collaborators)` in its constructor, plus a
  clock where it needs one.
  - **`Login.execute(username, password) -> tuple[User, str]`:**
    1. The throttle check runs **first**.
    2. An unknown user, a wrong password and a disabled account all give the same
       `UnauthorizedError("wrong username or password")` and count as a failure. A
       dummy hash is verified for unknown users, so the timing is the same.
    3. On success, it stores the token hash.
  - **`Logout.execute(raw_token)`:** deletes the token. An unknown token is ignored.
  - **`Authenticate.execute(raw_token) -> User`:** raises
    `UnauthorizedError("not logged in")` when the token is unknown, unused for more than
    180 days, or belongs to a disabled user. Otherwise it touches `last_used_at`.
  - **`CreateInvite.execute(admin_id, role) -> tuple[str, datetime]`:** raises
    `ForbiddenError` unless the caller is an admin. It returns the raw code and the
    expiry.
  - **`RedeemInvite.execute(code, username, password) -> tuple[User, str]`:**
    1. Validate the username pattern and password length, or raise
       `DomainError` with the rule.
    2. The invite must exist, be unused and be unexpired, or raise
       `UnauthorizedError("invalid or expired invite")`.
    3. In **one** unit of work: create the user with the invite's role, mark the invite
       used, and store a token.
  - **`BootstrapAdmin.execute(username, password) -> bool`:** creates an admin if no user
    has that name, and returns whether it created one. It never changes an existing
    user.
- **Settings:** `admin_username: str = "admin"` and
  `admin_password: SecretStr | None = None`.
  - `check_production` requires `admin_password` to be set, at least 12 characters, and
    not one of `{"change-me", "admin", "password"}`.
  - The error names the setting, never the value.
- **Start-up:** `serve.main` runs `BootstrapAdmin` after the packs, when
  `admin_password` is set, and prints `admin <name>: created` or `exists`.

- [ ] **Step 1: Write the failing tests**

These run on memory, with a fixed clock and `PlainHasher`:
- **`test_login_success_issues_a_working_token`**
- **`test_wrong_password_unknown_user_and_disabled_look_identical`:** Review Focus #1.
- **`test_throttle_blocks_after_five_failures_until_the_window_passes`:** the sixth
  attempt raises `TooManyAttemptsError` even with the right password. After 15 minutes
  on the clock it works again.
- **`test_only_token_hashes_are_stored`:** Review Focus #2.
- **`test_logout_revokes_the_token`**
- **`test_tokens_expire_after_180_idle_days`**
- **`test_invite_flow_creates_user_with_role_and_is_single_use`**
- **`test_expired_or_unknown_invite`**
- **`test_redeem_validates_username_and_password`**
- **`test_redeem_rejects_a_taken_username_and_keeps_the_invite_unused`**
- **`test_only_admins_create_invites`**
- **`test_bootstrap_admin_is_idempotent`**
- **`test_argon2_hasher_round_trip`**
- In `test_config.py`: **`test_prod_requires_a_strong_admin_password`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(accounts): login with throttle, hashed tokens, invites and admin bootstrap`

---

### Task 4: The REST API

**Files:**
- Create `application/{catalog,views}.py`, `entrypoints/wiring.py` and
  `entrypoints/api/{errors,auth,catalog,games}.py`.
- Modify `application/games.py`, `entrypoints/api/app.py` and `entrypoints/serve.py`.
- Create `tests/api_helpers.py`.
- Tests: `test_api_auth.py`, `test_api_games.py` and `test_api_e2e.py` (`docker`).

**Interfaces:**
- **Catalog use cases:**
  - `ListPacks.execute() -> list[PackInfo]`: published packs, sorted by id.
  - `ListArchetypes.execute(pack_id) -> list[ArchetypeInfo]`: resolved without
    validation from the latest chain, in registry order. An unknown pack raises
    `NotFoundError`.
- **Games:**
  - `ListGames.execute(owner_id) -> list[GameSummary]`: active and ended games, newest
    played first. The hero's name and level come from the party.
  - `ArchiveGame.execute(game_id, owner_id)`: sets the status to archived. It raises
    `NotFoundError` when the game isn't the caller's.
  - **`LoadGameWorld` now awaits `uow.lock_game(game_id)` before reading.** This fixes
    the torn read that was deferred from Plan 3. Archived games raise `NotFoundError`.
  - `GameRepository` gains `set_status(id, status)`, on both backends with a contract
    test.
- **`views.game_summary(game, hero) -> GameSummary`**
- **`Services`** (frozen dataclass): `login`, `logout`, `authenticate`,
  `create_invite`, `redeem_invite`, `bootstrap_admin`, `list_packs`, `list_archetypes`,
  `list_games`, `create_game`, `archive_game`, `load_world`, `play_commands`, `clock`.
- **`build_services(settings, uow_factory, hasher, *, clock=utc_now, seed_source=secrets.randbits(32) wrapper) -> Services`:**
  `LoginThrottle` is created once per `Services`.
- **`create_app(settings, engine, services) -> FastAPI`:**
  - it stores `services` on `app.state`
  - it mounts the routers under `/api/v1`
  - it calls `install_error_handlers`
- **Error mapping** (`install_error_handlers`), each returning an `ErrorResponse`:

  | Exception | Status | Code |
  |---|---|---|
  | `NotFoundError` | 404 | `not_found` |
  | `UnauthorizedError` | 401 | `unauthorized` |
  | `ForbiddenError` | 403 | `forbidden` |
  | `TooManyAttemptsError` | 429 | `too_many_attempts` |
  | `PackError` | 422 | `invalid_pack`, with `details` set to the errors |
  | `DomainError` | 400 | `rejected` |
  | `RequestValidationError` | 422 | `invalid_request`, with `details` as `loc: msg` |

- **`current_user`:** a dependency that reads `Authorization: Bearer <token>` and calls
  `authenticate`. A missing header or a malformed scheme raises `UnauthorizedError`.
- **Routes:**
  - `POST /auth/login` (LoginRequest) returns `TokenResponse`.
  - `POST /auth/logout` returns 204.
  - `POST /auth/redeem-invite` (RedeemInviteRequest) returns 201 with `TokenResponse`.
  - `GET /me` returns `UserInfo`.
  - `POST /invites` (InviteRequest, admin) returns 201 with `InviteResponse`.
  - `GET /packs` returns `list[PackInfo]`.
  - `GET /packs/{pack_id}/archetypes` returns `list[ArchetypeInfo]`.
  - `GET /games` returns `list[GameSummary]`.
  - `POST /games` (NewGameRequest) returns 201 with `CreatedResponse`.
  - `DELETE /games/{id}` returns 204 (archive).
  - Existing route: `GET /health`.
- **`serve.main`:** builds the services with `sql_uow_factory(engine)` and `Argon2Hasher()`.
- **`api_helpers.py`:**
  - `memory_app(**settings_overrides) -> tuple[FastAPI, Services]`
  - `async client(app) -> httpx.AsyncClient`
  - `async logged_in(app, services, username, role) -> str`, which seeds a user and
    returns their token

- [ ] **Step 1: Write the failing tests**

`test_api_auth.py` covers:
- the login, me and logout flow
- a wrong password giving 401 with an identical body for an unknown user
- six bad logins giving 429
- the invite flow through the API: an admin creates an invite, a player redeems it, and
  the player can't create invites (403)
- validation errors returned as `invalid_request` with `details`

`test_api_games.py` covers:
- the packs and archetypes lists
- a create, list and archive round trip
- another player's game giving 404 on `DELETE`
- an unknown pack giving 404
- a bad `NewGameRequest` giving 422

`test_api_e2e.py` (`docker`) runs the same flow on Postgres with the real
`Argon2Hasher`:
1. bootstrap packs and admin
2. log in as admin
3. create an invite and redeem it
4. create a warhammer game, then list it

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(api): REST endpoints for accounts, packs and games with one error format`

---

### Task 5: The play WebSocket

**Files:**
- Create `application/play.py`, `entrypoints/api/{play,sessions}.py` and
  `tests/test_play_ws.py`.
- Modify `application/views.py`.

**Interfaces:**
- **Views:**
  - `views.party_panel(world) -> Panel`: one row per member, label
    `"{name} L{level}"`, value `"HP {hp}/{max} · MP {mp}/{max}"`.
  - `views.inventory_panel(world) -> Panel`: rows of `(item name, count)` in item-name
    order, then `("Purse", "{coins} {currency}")`.
  - `views.sheet_panel(world) -> Panel`: the hero's `stat_numbers`, in order.
  - `views.help_panel() -> Panel`: rows of `(command, what it does)` for `party`,
    `inventory` (alias `inv`), `sheet` and `help`.
- **`PlayCommands(load_world)`:**
  - `async panel(game_id, owner_id, name) -> Panel` raises
    `DomainError("unknown command: /x")` for unknown names.
  - `placeholder_reply(text) -> list[ServerMessage]` returns:
    - `StoryBlock(kind="player", text=text, seq=None)`
    - `StoryBlock(kind="system", text="The game master isn't here yet — they arrive in a later update.", seq=None)`
    - `TurnDone()`
- **`PlaySessions`:**
  - `async attach(game_id, ws)`: if another socket holds the game, it sends that socket
    `Notice("This game was opened somewhere else.")` and closes it with `CLOSE_REPLACED`.
  - `detach(game_id, ws)`: only removes the entry if it still points at `ws`.
- **WebSocket `/api/v1/games/{id}/play`:**
  1. Accept, then authenticate from the `Authorization` header. On failure send
     `ErrorMessage` and close with 4003.
  2. Load the world. If the game is missing or not the caller's, close with 4004.
  3. Wait for the first frame (10 s timeout): it must parse as `Hello`, or close with
     4000. An incompatible version gets an `ErrorMessage` and a close with 4009.
  4. `attach`, then send `Welcome`.
  5. Loop:
     - an `Action` gets the placeholder reply
     - a `Command` gets its panel, or an `ErrorMessage(code="unknown_command")`
     - an unparseable frame gets `ErrorMessage(code="bad_message")` and the loop goes on
  6. `detach` in `finally`.

- [ ] **Step 1: Write the failing tests**

These use the Starlette `TestClient` over a memory app:
- **`test_hello_welcome_and_panels`:** `party`, `inv` and `sheet` each give the expected
  first rows.
- **`test_action_gets_placeholder_and_turn_done`**
- **`test_unknown_command_and_garbage_keep_the_connection`:** Review Focus #4.
- **`test_incompatible_protocol_closes_4009`** and **`test_no_hello_closes_4000`**
- **`test_bad_token_closes_4003`**
- **`test_other_players_game_closes_4004`**, plus an archived game (Review Focus #5)
- **`test_second_connection_takes_over`:** the first socket receives the `Notice`, then
  a 4001 close (Review Focus #3).

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Check the stack by hand**

1. Run `docker compose -f deploy/compose.yml up -d --build`.
2. Log in as the bootstrapped admin with curl.
3. Create an invite and redeem it.
4. Create a game.
5. Open the WebSocket with a short Python snippet (`websockets` is installed with
   uvicorn) and send `Hello` and `Command(name="party")`.

Expected: `Welcome`, then a party `Panel`. Ledger the transcript. Afterwards run
`docker compose -f deploy/compose.yml down -v`.

- [ ] **Step 4: Commit:** `feat(play): WebSocket with handshake, one live connection per game, and panels`

---

## After this plan

Plan 4b (the Textual client) follows:
- the server URL and login (or invite) screens
- per-OS credential storage through `platformdirs`
- the game list and new-game wizard over REST
- a play screen over the WebSocket that shows story blocks, panels and notices and sends
  actions and `/commands`
