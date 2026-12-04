# The admin panel on Tabler — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** the admin panel restyled on Tabler, with no change in behaviour.

**Spec:** `docs/superpowers/specs/2026-12-04-admin-tabler-design.md`.

## Global Constraints

- Vendored files only: `static/tabler/tabler.min.css`, `static/tabler/tabler.min.js`,
  `static/tabler/LICENSE` (core 1.7.5, MIT; icons 3.52.0, MIT); no CDN, no inline
  `<script>` or `style=`.
- CSP: `default-src 'self'; img-src 'self' data:; frame-ancestors 'none'`.
- Every existing admin test keeps passing on behaviour; tests that matched raw markup
  are updated to match the same text in the new markup.
- Finish every task with the full `uv run pytest -q`.

## Review Focus

1. A page that loads anything from another origin, or uses inline script/style.
2. A form whose CSRF field or action got lost in the restyle.
3. A flash message or refusal sentence no longer shown.
4. Secrets on the settings page (keys still only "set"/"not set").
5. Narrow screens: the sidebar collapses and tables scroll instead of overflowing.

---

### Task 1: The shell — assets, base layout, login, alerts, theme toggle

**Files:** `entrypoints/admin/static/tabler/*` (vendored), `static/admin.js`,
`static/admin.css` (only what Tabler lacks), `templates/_icons.html` (a `icon(name)`
macro with the outline SVGs used), `templates/base.html`, `templates/login.html`,
`templates/forbidden.html`, `entrypoints/api/app.py` (CSP), tests in
`packages/server/tests/test_admin_web.py`.

- [ ] **Step 1: failing tests:** `test_every_admin_page_loads_only_its_own_files`
  (each GET page: every `src=`/`href=` of `<script>`/`<link>` is `/admin/static/…`; no
  `<script>` without `src`; no `style="`), `test_the_csp_allows_data_images_only_extra`,
  `test_the_sidebar_marks_the_current_page`, `test_flash_messages_are_alerts`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(admin): Tabler shell — sidebar, alerts, login, light/dark`

### Task 2: The pages

**Files:** every other template (dashboard, users, user, invite, games, game,
delete_game, packs, pack, pack_report, pack_entries, _versions, _default_form, data,
data_table, settings, audit), `static/admin.css`, `test_admin_web.py`.

- [ ] **Step 1: failing tests:** `test_dashboard_shows_stat_cards`,
  `test_lists_show_status_badges` (games: active/archived/ended; pack versions:
  draft/published), `test_destructive_buttons_are_red` (delete game, discard draft,
  disable user), `test_tables_scroll_on_narrow_screens` (each table inside
  `.table-responsive`).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(admin): every page on Tabler`
