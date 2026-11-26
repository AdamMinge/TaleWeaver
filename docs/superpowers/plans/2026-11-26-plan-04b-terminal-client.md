# Plan 4b: The Terminal Client — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `taleweaver` opens a Textual app that friends use to play.

- **First run:** it asks for the server address, then for a login or an invite code.
- **Credentials:** remembered per OS user, on Windows and Linux.
- **Game list:** continue, start a new game, archive, log out.
- **New-game wizard:** pack, then class, hero name, title and premise.
- **Play screen:** in the style of Claude Code.
  - a scrolling story
  - one input line, plus slash commands
  - numbered suggestions that a typed number picks
  - a side panel showing the last `/party`, `/inv` or `/sheet`
  - a status line
- **Connection:** it reconnects by itself after a dropped connection, and says why when
  it can't.

**Architecture:** This is milestone 4, second half (spec §12), on top of Plan 4a's API.
The client depends only on `taleweaver_protocol`, httpx, websockets, platformdirs,
pydantic and Textual. It never imports the engine or the server.

It is built in layers, each tested on its own:

1. **Pure modules:** `config` (the credentials file) and `input` (parsing a typed line
   into protocol messages).
2. **`api`:** an httpx client for every REST endpoint, raising `ApiError`.
3. **`connection`:** the play WebSocket. It runs the `Hello` handshake and turns close
   codes into reasons a player can read.
4. **`ui/`:** Textual screens. They get their collaborators through one `ClientServices`
   value, so tests can pass fakes.

Workspace end-to-end tests run the real client against the real server (in-memory
storage) in the same process. REST goes over httpx `ASGITransport`. The WebSocket goes to
an in-process uvicorn server on a free port.

**Tech Stack:** Textual 8 (`App.run_test()` pilot), httpx, websockets 17
(`websockets.asyncio.client.connect`), platformdirs, and pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`: §12 (the client and
its distribution), §11 (WebSocket and resync) and §18 #3 (Windows support).

## Global Constraints

- **The client stays thin:**
  - every number on screen comes from the server
  - no engine or server imports, which import-linter enforces
- **Dependencies** (client): `textual>=8.2`, `websockets>=17`, `platformdirs>=4.14`.
- **Confinement** (`tests/confinement.py` `RULES`):
  - `"httpx": ["taleweaver_client.api", "taleweaver_client.server_check"]`
  - `"websockets": ["taleweaver_client.connection"]`
- **Credentials:**
  - stored at `platformdirs.user_config_path("taleweaver") / "credentials.json"`
  - JSON fields: `server_url`, `username`, `token`
  - written atomically (temp file, then rename)
  - mode `0o600` on POSIX; Windows relies on the per-user profile folder
  - the token is never printed or logged
- **Errors the player sees** are short sentences: the server's `ErrorResponse.message`
  when it sent one, else a generic `"The server answered {status}."` or
  `"Cannot reach {url}."`. There are never tracebacks on screen.
- **Windows:** no POSIX-only calls outside the `os.name != "nt"` guard. The client's
  tests run in the Windows CI job (Plan 1's `ci.yml`).
- **Gates:** the full suite `uv run pytest -q` stays green, and every task's completion
  run is the full suite.
- **Commit messages** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A server that drops the connection mid-game:** the client shows "Reconnecting…",
   retries with backoff (1, 2, 5, 10 s, then every 10 s), and resumes with a new `Hello`.
   It stops retrying with a clear message on 4001 (opened elsewhere), 4003 (logged out),
   4004 (game gone) or 4009 (update needed) (Task 3 and Task 5).
2. **An expired or revoked token at start-up:** the client goes to the login screen with
   "Please log in again." and clears the stored token. It doesn't crash or loop (Task 4).
3. **A server that answers non-JSON or an unexpected body,** such as an HTML 502 page from
   a proxy, or Starlette's `{"detail": ...}` for unknown routes (a deferred 4a minor). This
   becomes an `ApiError` with a readable message (Task 2).
4. **A credentials file that is corrupt, half-written or has the wrong shape:** it's
   treated as "not logged in" and overwritten on the next login. The app never refuses to
   start (Task 1).
5. **Typing:**
   - a number with no suggestions shown is sent as an action
   - a lone `/` or an unknown `/x` is forwarded to the server, which answers
     `unknown_command`
   - `/quit` and `/q` leave the play screen locally
   - input is stripped, and empty lines are ignored

   (Task 1 and Task 5.)

---

## File Structure

```
packages/client/src/taleweaver_client/
  config.py        Credentials, CredentialStore(path), default_store()
  input.py         ParsedInput = Send | Local; parse_input(text, suggestions) -> ParsedInput | None
  api.py           ApiError, ApiClient(base_url, token, transport) — every REST call
  connection.py    CloseReason, PlayConnection.open(...), messages(), send(...), close()
  services.py      ClientServices(store, api_factory, connection_factory)
  ui/__init__.py
  ui/app.py        TaleWeaverApp(services)
  ui/connect.py    ConnectScreen (server URL)
  ui/login.py      LoginScreen (login | redeem invite)
  ui/games.py      GamesScreen (list, continue, archive, logout)
  ui/new_game.py   NewGameScreen (pack → class → names → premise)
  ui/play.py       PlayScreen (story, input, side panel, status line, reconnect)
  ui/story.py      render_block(StoryBlock) -> rich.text.Text
  ui/app.tcss      styles
  cli.py           no args → run the app; keeps --version and ping
packages/client/tests/
  client_fakes.py  FakeApi, FakeConnection, memory credential store
  test_config.py  test_input.py  test_api.py  test_connection_reasons.py
  test_ui_flow.py  test_play_screen.py  test_story.py
tests/test_client_server.py   real client ↔ real server (in-process): REST, WebSocket, a pilot run
```

Add `packages/client/tests` to the pytest pythonpath.

---

### Task 1: Credentials and input parsing

**Files:** create `config.py` and `input.py`, and add the dependencies to the client's
`pyproject.toml`. Tests go in `test_config.py` and `test_input.py`.

**Interfaces (Produces):**
- **`Credentials(server_url: str, username: str | None = None, token: str | None = None)`**
  (frozen pydantic, `extra="ignore"`).
- **`CredentialStore(path: Path)`:**
  - `load() -> Credentials | None` returns None when the file is missing, unreadable,
    not JSON, or the wrong shape.
  - `save(c)` writes atomically, then chmods to 600 on POSIX.
  - `forget_token() -> None` keeps the server and username, and drops the token.
- **`default_store() -> CredentialStore`**
- **`input.py`:**
  - `Send(message: Action | Command)` and `Local(name: Literal["quit"])`, both frozen
    dataclasses.
  - `parse_input(text: str, suggestions: Sequence[str]) -> Send | Local | None`:
    - the text is stripped, and an empty line gives `None`
    - `/q` and `/quit` give `Local("quit")`
    - `/name args…` gives `Command(name, args)`, and a lone `/` gives `Command(name="")`
    - a bare integer `n` with `1 ≤ n ≤ len(suggestions)` gives
      `Action(text=suggestions[n-1])`
    - anything else gives `Action(text)`

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_round_trip_and_permissions`:** a POSIX-only check that the mode is `0o600`.
- **`test_corrupt_or_wrong_shape_file_is_not_logged_in`:** parametrize over bad JSON,
  `[]`, `{"token": 1}` and an empty file.
- **`test_forget_token_keeps_server_and_name`**
- **`test_save_is_atomic`:** the temp file is gone afterwards, and a failure while
  writing leaves the old file intact (simulate with a monkeypatched `os.replace` that
  raises).
- **`test_parse_input` table:**
  - `""` gives None, `"  "` gives None
  - `"look"` gives `Action`
  - `"/party"` gives `Command`, and `"/inv  potion"` gives a `Command` with args
    `["potion"]`
  - `"/"` gives `Command(name="")`
  - `"/q"` gives `Local`
  - `"2"` with two suggestions gives the second suggestion's `Action`
  - `"3"` with two suggestions gives `Action("3")`, and `"1"` with none gives
    `Action("1")`

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(client): credential store and input parsing`

---

### Task 2: The REST client

**Files:** create `api.py`, add the `httpx` confinement row, and test in `test_api.py` and
`tests/test_client_server.py` (the REST part).

**Interfaces:**
- **`ApiError(Exception)`:**
  - attributes: `status: int | None` (None when the server can't be reached), `code: str`,
    `message: str`
  - `str(e) == message`
- **`ApiClient(base_url: str, token: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 10.0)`:**
  - `base_url` is normalized with `normalize_server_url`, and `/api/v1` is appended.
  - It's an async context manager.
  - `with_token(token) -> ApiClient` returns a copy sharing the transport settings.
  - Methods, each returning protocol models:
    - `login(username, password) -> TokenResponse`
    - `redeem_invite(code, username, password) -> TokenResponse`
    - `logout()`
    - `me() -> UserInfo`
    - `packs() -> list[PackInfo]`
    - `archetypes(pack_id) -> list[ArchetypeInfo]`
    - `games() -> list[GameSummary]`
    - `create_game(NewGameRequest) -> UUID`
    - `archive_game(game_id)`
- **Error handling** (one private `_request`):
  - A transport error gives `ApiError(None, "unreachable", f"Cannot reach {base}.")`.
  - A non-2xx answer whose body parses as `ErrorResponse` gives
    `ApiError(status, code, message)`.
  - Any other non-2xx answer gives `ApiError(status, "http_error", f"The server answered {status}.")`.
  - A 2xx answer that doesn't parse as the expected model gives
    `ApiError(status, "bad_response", "The server sent something unexpected.")`.

- [ ] **Step 1: Write the failing tests**

`test_api.py` uses `httpx.MockTransport`:
- **`test_error_response_becomes_api_error`**
- **`test_html_502_and_detail_bodies_are_readable`:** Review Focus #3.
- **`test_unreachable`**
- **`test_bad_success_body`**
- **`test_bearer_header_sent`**

`tests/test_client_server.py::test_api_client_against_the_real_server` uses the server's
`memory_app()` from `api_helpers` over `ASGITransport` to:
1. log in as admin
2. create an invite and redeem it
3. list the packs and the archetypes
4. create, list and archive a game

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(client): REST client with readable errors`

---

### Task 3: The play connection

**Files:** create `connection.py`, add the `websockets` confinement row, and test in
`test_connection_reasons.py` and `tests/test_client_server.py` (the WebSocket part).

**Interfaces:**
- **`CloseReason`** (frozen dataclass): `code: int | None`, `message: str`,
  `retry: bool`.
- **`reason_for(code: int | None) -> CloseReason`:**

  | Code | Message | Retry |
  |---|---|---|
  | 4001 | "This game was opened somewhere else." | no |
  | 4003 | "You were logged out. Please log in again." | no |
  | 4004 | "This game no longer exists." | no |
  | 4009 | "This server needs a newer TaleWeaver. Run \"taleweaver update\"." | no |
  | 4000 | "The server didn't understand the client." | no |
  | 1000 or 1001 | "The server closed the connection." | yes |
  | None or anything else | "Connection lost." | yes |

- **`play_url(base_url, game_id) -> str`:** `http` becomes `ws` and `https` becomes
  `wss`, giving `/api/v1/games/{id}/play`.
- **`PlayConnection`:**
  - `@classmethod async open(base_url, token, game_id, *, after_seq=0) -> tuple[PlayConnection, Welcome]`
    connects with `Authorization: Bearer`, sends `Hello(PROTOCOL_VERSION, after_seq)` and
    reads the first message.
    - A `Welcome` returns `(conn, welcome)`.
    - An `ErrorMessage` followed by a close raises `ConnectionRefused(reason_for(code), server_message)`.
    - A transport failure raises `ConnectionRefused(reason_for(None), ...)`.
  - `async messages() -> AsyncIterator[ServerMessage]` yields parsed messages, skipping
    unparseable ones. It ends by raising `ConnectionLost(reason)` with the close code's
    reason.
  - `async send(message: Action | Command)`
  - `async close()`
- **`ConnectionFactory = Callable[[str, str, UUID], Awaitable[tuple[PlayConnection, Welcome]]]`**

- [ ] **Step 1: Write the failing tests**

`test_connection_reasons.py` tests:
- the reason table
- `play_url` for http, https and a trailing slash

`tests/test_client_server.py` starts the server's memory app with
`uvicorn.Server(Config(app, port=0, log_level="warning"))` in a task and reads the port
from `server.servers[0].sockets[0]`. It covers:
- **`test_connection_handshake_and_commands`:** a `Welcome`, then `/party` gives a
  `Panel`.
- **`test_taken_over_connection_ends_with_4001_reason`**
- **`test_bad_token_is_refused_with_4003_reason`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(client): play WebSocket connection with readable close reasons`

---

### Task 4: The app shell: connect, login, game list and new-game wizard

**Files:**
- Create `services.py`, `ui/{__init__,app,connect,login,games,new_game}.py`,
  `ui/app.tcss` and `client_fakes.py`.
- Tests: `test_ui_flow.py`.

**Interfaces:**
- **`ClientServices`** (frozen dataclass):
  - `store: CredentialStore`
  - `api_factory: Callable[[str, str | None], ApiClient]`, taking the base URL and the
    token
  - `connection_factory: ConnectionFactory`
- **`default_services() -> ClientServices`**
- **`TaleWeaverApp(services)`:**
  - **On mount:**
    1. Load the credentials.
    2. With no server, push `ConnectScreen`.
    3. With a server but no token, push `LoginScreen`.
    4. Otherwise call `api.me()`. On success push `GamesScreen`. On an `ApiError` with
       status 401, run `store.forget_token()` and push `LoginScreen` with the notice
       "Please log in again." (Review Focus #2). On any other `ApiError`, push
       `ConnectScreen` with its message.
- **`ConnectScreen`:**
  - one `Input` (`#server`) and a "Connect" button
  - it checks the server with `check_server` (Plan 1); a failure shows its message
  - on success it saves `Credentials(server_url)` and switches to `LoginScreen`
- **`LoginScreen`:**
  - **Tabs:** "Log in" (`#username`, `#password`) and "I have an invite" (`#code`,
    `#new-username`, `#new-password`).
  - **On success:** it saves the credentials with the token and switches to
    `GamesScreen`.
  - **On error:** it shows the error message in `#error`.
- **`GamesScreen`:**
  - an `OptionList` (`#games`): one line per game,
    `"{title} — {hero_name} L{level} · {last played, local date}"`
  - **Keys:**
    - `enter`: continue the selected game (push `PlayScreen`, Task 5)
    - `n`: new game (push `NewGameScreen`)
    - `a`: archive the selected game, after a `y/n` confirm in the footer, then reload
    - `l`: log out (`api.logout()`, `store.forget_token()`, switch to `LoginScreen`)
    - `q`: quit
  - an empty list shows "No games yet — press n to start one."
- **`NewGameScreen`:**
  - **The steps:**
    1. Choose a pack (`OptionList` `#packs`).
    2. Choose a class (`OptionList` `#archetypes`). Each class shows its top attributes.
    3. Enter the hero name (`#hero`), title (`#title`) and premise (`#premise`, a
       `TextArea`), then "Start".
  - **On success** it pushes `PlayScreen` for the new game.
  - **Validation** errors from the server show in `#error`.
  - **Esc** goes back one step.

- [ ] **Step 1: Write the failing tests**

These are Textual pilot tests over `FakeApi` (in memory) and a memory `CredentialStore`
in `tmp_path`:
- **`test_first_run_connect_then_login_lands_on_games`**
- **`test_redeem_invite_tab_creates_account`**
- **`test_expired_token_goes_to_login_with_notice`:** Review Focus #2.
- **`test_wrong_password_shows_message`**
- **`test_new_game_wizard_creates_and_opens_play`:** assert that the `PlayScreen`
  placeholder is pushed with the new id.
- **`test_archive_needs_confirmation`**
- **`test_logout_forgets_token`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(client): Textual app with connect, login, game list and new-game wizard`

---

### Task 5: The play screen

**Files:** create `ui/story.py` and `ui/play.py`, and modify `cli.py`. Tests go in
`test_story.py`, `test_play_screen.py` and `tests/test_client_server.py` (a pilot run).

**Interfaces:**
- **`render_block(block: StoryBlock) -> Text`:**
  - `player`: `"▸ {text}"`, bold
  - `system`: dim italic
  - `dialogue`: `"{speaker}: "` in a colour chosen per speaker (a stable hash into
    6 colours), followed by the text
  - `roll`: `"🎲 {text}"`
  - `change`: `"◆ {text}"`
  - `narration`: plain
- **`PlayScreen(game_id: UUID, title: str)`:**
  - **The layout:**
    - `RichLog` `#story`, which wraps and scrolls to the end
    - `Input` `#input`, with the placeholder "What do you do?"
    - `Static` `#status`: `"{hero} · {title}"`, plus "Reconnecting…" while reconnecting
    - a side `Static` `#panel`, hidden until a `Panel` arrives. Tab toggles it, and Esc
      on an empty input hides it.
  - **Lifecycle:** a Textual worker opens the connection and loops over `messages()`:
    - `StoryBlock`: written to the log
    - `TurnDone`: the suggestions are kept and written as `"  1) …  2) …"`
    - `Panel`: shown in `#panel` as `label  value` rows
    - `Notice`: written as a system line
    - `ErrorMessage`: written in red
  - **Input:** goes through `parse_input`. `Local("quit")` pops the screen back to the
    games, and `Send` sends the message.
  - **Reconnect:**
    - On `ConnectionLost` with `retry`, show "Reconnecting…" and wait for each backoff
      step in turn: 1, 2, 5, then 10 seconds. The schedule comes from an injectable
      `backoff: Iterable[float]`, so tests use zeros.
    - Reopen. If it works, write "Reconnected." and carry on.
    - A reason without retry is written in red, and after the player presses a key the
      screen returns to the games.
- **`cli.main`:** with no arguments it runs `TaleWeaverApp(default_services())`. The
  `--version` and `ping URL` options are unchanged.

- [ ] **Step 1: Write the failing tests**

`test_story.py` covers each kind's prefix and style, and that a speaker's colour is
stable.

`test_play_screen.py` uses a pilot with a `FakeConnection` that is scripted per test:
- **`test_welcome_story_turn_done_and_numbered_suggestion`:** typing `1` sends the first
  suggestion as an `Action`.
- **`test_panel_shows_and_tab_toggles`**
- **`test_lost_connection_reconnects`:** Review Focus #1. Backoff is zero, and the second
  open succeeds.
- **`test_replaced_connection_does_not_retry`**
- **`test_quit_returns_to_games`**
- **`test_empty_input_sends_nothing`**

`tests/test_client_server.py::test_pilot_plays_against_the_real_server` runs the full
`TaleWeaverApp`, with real `ApiClient` and `PlayConnection` factories, against the
in-process uvicorn memory server:
1. connect and log in as a seeded user
2. create a game in the wizard
3. type `/party` and see a panel row containing "HP"
4. type `look around` and see the placeholder system line

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Check the real terminal by hand**

Run the compose stack and log in with the bootstrapped admin, either by running
`uv run taleweaver` in a terminal or with `textual run --dev`. Then:
1. Take an SVG screenshot of the games screen and the play screen with
   `app.save_screenshot` from a pilot script.
2. Attach the two screenshots to the ledger.

- [ ] **Step 4: Commit:** `feat(client): play screen with story, panels, suggestions and reconnect`

---

## After this plan

Milestone 4 is complete. Plan 5 (the GM brain) follows:
- the `LLMClient` adapters, metering and limits
- the context builder, and Decide → Resolve → Narrate → Record
- stored story blocks with `seq`, and resync
- memory upkeep and the recap
