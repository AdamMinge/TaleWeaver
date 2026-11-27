# Plan 8a: The Admin Shell, Dashboard and Users — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An admin can open `/admin` in a browser, sign in, and see the server at a
glance:
- **The dashboard:** active games, spend today and this month across all players, and the
  job queue's health.
- **Users:**
  - a list with each player's spend and limits
  - invites
  - creating an account
  - disabling and enabling
  - resetting a password (which signs the player out everywhere)
  - per-user limits
  - each user's games and spend
- **An audit log** records every admin action.

**Architecture:** Milestone 8 (spec §16) has three plans:
- **8a (this plan):** the admin shell, the dashboard and users.
- **8b:** the games inspector, JSON export, and the data browser.
- **8c:** packs (upload, validate, publish, export, browse, default) and server settings
  (models, prices, limits, memory cadence).

This plan's structure:
- **`application/admin.py`** holds the admin use cases. Every one that changes something
  writes an `AuditEntry` in the same unit of work.
- **`entrypoints/admin/`** is the web layer: a router mounted at `/admin`, Jinja2
  templates and one stylesheet.
  - Pages are server-rendered.
  - Forms post and then redirect (POST-redirect-GET).
- **The session** is the existing auth token, issued by the existing `Login` and checked
  by `Authenticate`. It lives in a cookie instead of a header, and only admins may use the
  pages.
- **CSRF:** every form carries a token derived from the session (an HMAC with the token
  secret), checked on every POST.

**Tech Stack:** FastAPI, Jinja2 (`Jinja2Templates`, autoescape on), `python-multipart`
(form posts), SQLAlchemy Core and Alembic (migration 0010, `audit_log`), and FastAPI's
`TestClient` for the tests.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §11 Admin panel: the dashboard, users, and the audit log
- §11 Auth: the admin panel uses a cookie session with CSRF protection
- §10: `audit_log`
- §8.4: per-user limit overrides

## Global Constraints

- **Admins only.**
  - Every `/admin` page except `/admin/login` requires a session whose user is an admin
    and not disabled. Anyone else is redirected to `/admin/login`.
  - A player's valid token gets a 403 page, `"Admins only."`.
- **The session cookie:**
  - It's named `tw_admin`, `HttpOnly`, `SameSite=Strict`, `Path=/admin`, and `Secure`
    when `environment == "prod"`.
  - Its value is the raw auth token from `Login`. Logging out deletes the token on the
    server and clears the cookie.
- **CSRF:**
  - Every POST form has a hidden `csrf` field:
    `hmac_sha256(token_secret, "admin-csrf:" + raw_token)` in hex.
  - A POST without it, or with a wrong one, gets a 403 (`"The form expired — reload the
    page."`) and changes nothing.
  - `/admin/login` is exempt, since it has no session yet; `SameSite=Strict` covers it.
- **No secrets on pages:**
  - Password hashes and token hashes are never rendered.
  - An invite code is shown once, on the page right after creating it, and never again.
  - Logs never carry passwords or codes.
- **Escaping:** Jinja autoescape is on for every template. Usernames and game titles are
  shown escaped.
- **Audit:** every change writes
  `AuditEntry(at, admin_id, action, target, detail)` in the same unit of work as the
  change itself:
  - `action` is one of `"invite"`, `"create_user"`, `"disable_user"`, `"enable_user"`,
    `"reset_password"` or `"set_limits"`
  - `target` is the username
  - `detail` is a small JSON with no secrets
- **Guards:**
  - An admin can't disable themselves (`"You can't disable your own account."`).
  - Usernames follow the existing account rules.
  - A new password follows the existing minimum length.
- **Imports:**
  - `jinja2` and `multipart` are imported only in `taleweaver_server.entrypoints`. These
    are new rows in `tests/confinement.py`.
  - The import-linter layers are unchanged.
- **No JavaScript.** Plain HTML forms. HTMX can be added later without changing routes
  (see Settled here).
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Who gets in.** These must all reach no admin page and no admin action:
   - no cookie
   - a tampered, expired or logged-out cookie
   - a player's token
   - a disabled admin
   - a token sent as a header rather than the cookie

   Each is refused before any data is read.
2. **CSRF and replays.**
   - A POST with the right cookie but no `csrf`, or another session's `csrf`, is refused
     and changes nothing.
   - GET requests never change anything.
3. **Reset password and disable.**
   - Resetting revokes every token of that user, the WebSocket included: the next
     authentication fails.
   - Disabling also revokes their tokens.
   - The admin's own session survives both when they target someone else.
4. **Escaping and secrets.**
   - A username or game title with `<script>` renders as text.
   - Hashes never appear in any page's HTML.
   - The one-time invite code isn't in the audit row or the logs.
5. **Dashboard numbers.**
   - Spend sums every user's usage since UTC midnight and since the first of the month.
   - Job counts match the queue (queued, running, failed, and the oldest queued age).
   - An empty server shows zeros, not errors.

---

### Task 1: Audit log and admin use cases

**Files:**
- Create: `adapters/db/migrations/versions/0010_audit_log.py`, adding `audit_log(id uuid
  pk, at timestamptz, admin_id uuid fk users, action text, target text, detail jsonb)`
  and an index on `at`. Its downgrade refuses while the table holds rows.
- Modify: `adapters/db/tables.py`, `adapters/db/repositories.py`, `tests/fakes.py`, and
  `domain/ports.py`, which gains:
  - `AuditRepository`: `add(entry)` and `recent(limit, offset) -> list[AuditEntry]`,
    newest first
  - `UserRepository`: `list() -> list[User]` (by username) and `save(user)`
  - `UsageRepository`: `spent_all(since) -> Decimal`
  - `GameRepository`: `recent(limit) -> list[Game]`, across owners by last played,
    excluding archived ones
  - `JobRepository`: `counts(now) -> JobCounts(queued, running, failed,
    oldest_queued_seconds)`
  - `UnitOfWork.audit`
- Modify: `domain/models.py` (`AuditEntry`, `JobCounts`)
- Create: `application/admin.py`:
  - `Dashboard(uow_factory, clock).execute() -> DashboardView`, with `games` (recent with
    owner names and hero), `spend_today`, `spend_month` and `jobs`
  - `ListUsers(...).execute() -> list[UserRow]`: the user, today's and this month's
    spend, and their effective limits
  - `UserDetail(...).execute(username) -> UserDetailView`: the user, their games and spend
  - `CreateUser(..., hasher).execute(admin, username, password, role)`
  - `SetDisabled(...).execute(admin, username, disabled)`, which revokes tokens when
    disabling
  - `ResetPassword(..., hasher).execute(admin, username, password)`, which revokes tokens
  - `SetLimits(...).execute(admin, username, daily, monthly)`, where `None` means the
    server default
  - `AuditLog(...).execute(limit, offset) -> list[AuditEntry]`
  - `CreateInvite` is reused and gains the audit row
- Test: `test_repository_contract.py` (memory and SQL) and
  `packages/server/tests/test_admin.py` (new)

**Interfaces:** each admin use case takes the acting admin's `User` and raises
`ForbiddenError` for a non-admin. Errors meant for the admin are `DomainError`s with
sentences.

- [ ] **Step 1: Write the failing tests.**
  - **Contract:**
    - `test_audit_add_and_recent_newest_first`
    - `test_users_list_and_save`
    - `test_spent_all_sums_every_user`
    - `test_recent_games_across_owners_skip_archived`
    - `test_job_counts`
  - **`test_admin.py`:**
    - `test_dashboard_on_an_empty_server_is_zeros`
    - `test_dashboard_counts_spend_games_and_jobs`
    - `test_create_user_and_its_audit_row`
    - `test_disable_revokes_tokens_and_refuses_self`
    - `test_reset_password_revokes_and_logs_in_with_the_new_one`
    - `test_set_limits_overrides_and_clears`
    - `test_invite_is_audited_without_its_code`
    - `test_players_are_forbidden`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): audit log and the admin use cases"`

---

### Task 2: The admin shell — sign-in, CSRF, layout and the dashboard

**Files:**
- Modify: `packages/server/pyproject.toml`, adding `jinja2>=3.1` and
  `python-multipart>=0.0.20`; `tests/confinement.py`, adding rows for `jinja2` and
  `multipart`
- Create: `entrypoints/admin/__init__.py`, `entrypoints/admin/routes.py`,
  `entrypoints/admin/session.py`, `entrypoints/admin/templates/` (`base.html`,
  `login.html`, `dashboard.html`, `forbidden.html`) and `entrypoints/admin/static/admin.css`
- Modify: `entrypoints/api/app.py` (mounts the admin router at `/admin` and its static
  files at `/admin/static`), `entrypoints/wiring.py` (`Services` gains the admin use
  cases)
- Test: `packages/server/tests/test_admin_web.py` (new)

**Interfaces:**
- **`session.py`:**
  - `csrf_token(secret, raw_token) -> str`
  - `async def admin_user(request) -> AdminSession`: the dependency that reads the
    cookie, authenticates, and requires an admin. It raises `NotSignedIn` (a redirect to
    login) or `NotAdmin` (a 403 page).
  - `check_csrf(session, form_value)`
- **Routes:**
  - `GET /admin/login`, `POST /admin/login` (sets the cookie and redirects to `/admin`)
  - `POST /admin/logout`
  - `GET /admin` (the dashboard)
- **`base.html`:**
  - The top bar: `TaleWeaver admin`, links to Dashboard, Users and Audit, the signed-in
    name, and a logout button (a form with `csrf`).
  - A flash line taken from the `?done=` query, for messages after redirects. It is
    escaped.
- **The dashboard:**
  - The spend cards ("Today $1.23 · This month $4.56").
  - The jobs card ("3 queued · 1 running · 0 failed · oldest 42 s").
  - A table of recent games: title, owner, hero, last played and status.

- [ ] **Step 1: Write the failing tests** in `test_admin_web.py`, with `TestClient` over
  `memory_app`:
  - `test_login_sets_a_strict_http_only_cookie`: checks the attributes, and that a wrong
    password gives the login page again with `"Wrong username or password."`.
  - `test_pages_redirect_without_a_session`: `/admin` redirects to `/admin/login`.
  - `test_players_and_disabled_admins_are_refused`
  - `test_a_header_token_is_not_a_session`
  - `test_logout_revokes_the_token`
  - `test_post_without_csrf_is_refused`: uses logout, the only POST so far.
  - `test_dashboard_shows_spend_jobs_and_games_escaped`: a game titled `<script>x` shows
    as `&lt;script&gt;x`.
  - `test_prod_cookie_is_secure`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): sign-in, CSRF, layout and the dashboard"`

---

### Task 3: The users and audit pages

**Files:**
- Create: templates `users.html`, `user.html`, `invite.html` and `audit.html`
- Modify: `entrypoints/admin/routes.py`
- Test: `test_admin_web.py`

**Interfaces (routes):**
- `GET /admin/users`: a table of username, role, disabled, spend today and this month,
  and limits. It also has a "create user" form and an "invite" form (the role chosen).
- `POST /admin/users`: creates a user, then redirects to `/admin/users?done=…`.
- `POST /admin/invites`: renders `invite.html` with the code shown once and a note that
  it won't be shown again. It doesn't redirect, so a reload asks to resubmit and never
  shows the code again.
- `GET /admin/users/{username}`:
  - the user's games (title, status, last played, turn)
  - their spend
  - a limits form
  - disable or enable
  - a password reset form
- `POST /admin/users/{username}/limits`, `/disable`, `/enable` and `/password`: each
  redirects to the user page with a `done` message.
- `GET /admin/audit?page=n`: 50 rows per page, newest first.

- [ ] **Step 1: Write the failing tests:**
  - `test_users_page_lists_spend_and_limits`
  - `test_create_user_from_the_form_then_log_in_as_them`
  - `test_invite_shows_the_code_once`: the page shows it, while the audit page and the
    users page don't.
  - `test_limits_form_sets_and_clears`: blank means the default.
  - `test_disable_enable_and_reset_from_the_user_page`: the target's token stops working
    after a reset, and the admin's session still works.
  - `test_cannot_disable_yourself_shows_the_message`
  - `test_audit_page_pages_newest_first`
  - `test_no_hash_in_any_page`: `"$argon2"` and `"plain:"` (the test hasher's prefix)
    appear in no page's HTML.
  - `test_every_form_has_csrf`: each `<form method="post">` on every page has the hidden
    `csrf` input.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): users, invites, limits and the audit log pages"`

---

## Settled here

- **Plain forms first, no JavaScript.** Every admin action is a form post followed by a
  redirect, which is testable with `TestClient` and works in any browser. HTMX (spec §4)
  can later enhance tables (sorting, inline edits) on the same routes. The admin pages
  are small enough that full page loads are fine.
- **The session is an auth token in a cookie.** No new session store: `Login`,
  `Authenticate` and `Logout` already exist, and revoking tokens signs admins out like
  players.
- **The audit log records admin actions only.** Players' own actions are in the story
  and the turns.
