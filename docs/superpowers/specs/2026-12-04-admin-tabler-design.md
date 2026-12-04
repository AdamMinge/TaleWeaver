# The admin panel on Tabler

**Status:** approved 2026-12-04 (a small change: this is its short design).

**Intent.** The admin panel works but looks like plain HTML. The owner wants a modern
look built from an existing component kit rather than hand-written CSS.

**Approaches.** Tabler, a free Bootstrap 5 admin kit (chosen: sidebar, cards, stat
tiles, tables, badges, alerts, dark mode ready-made); plain Bootstrap 5 (fewer admin
pieces, more of our own styling); Pico CSS (classless, still reads as "simple").
Tailwind/DaisyUI need a Node build or a CDN; starlette-admin was rejected in 8b.

**Design.**
- `@tabler/core` 1.7.5 (CSS and JS) is vendored under `/admin/static/tabler/` with its
  MIT license, verified against npm's published SHA-512; never loaded from a CDN.
  Icons are Tabler Icons 3.52.0 outline SVGs, inlined by a Jinja macro (no icon font).
- The admin CSP gains only `img-src 'self' data:` (Tabler draws form arrows and checks
  as `data:` SVGs). Scripts stay `'self'`: no inline scripts or styles.
- Layout: a sidebar (collapsing to a menu on narrow screens) with icons; pages as
  cards; tables with status badges; dashboard stat cards; flash messages as alerts;
  destructive actions as red buttons; the login page a centred card.
- Light/dark: a top-bar toggle, remembered in the browser (`localStorage`), run by
  one small script file, `admin.js`.
- Unchanged: routes, forms, CSRF, flash cookies, every behaviour and every message.

**Constraints.** Every admin page loads only same-origin files (a test checks each
page's `<link>`/`<script>` sources); the hardening headers stay; the server needs no
new Python dependency.

**Left to the builder.** Which Tabler components each page uses; the exact icons;
small wording around headings (never the existing messages).
