# TaleWeaver

A tabletop role-playing game with an AI game master, hosted on a server and played in a
browser. A strict rules engine decides every roll, and the model narrates.

## Quick start (development)

You need [uv](https://docs.astral.sh/uv/), Node 22 and Docker.

```bash
uv sync
(cd web && npm ci && npx playwright install chromium)
cp .env.example .env                                  # dev defaults; edit for real use
docker compose -f deploy/compose.yml up -d --build    # Postgres + the API and the game on localhost:8000
```

Open http://localhost:8000 and log in as the admin from `.env`. To work on the web client
with live reload, run `npm run dev` in `web/` (http://localhost:5173, the API proxied to
:8000).

## Playing

Open your server's address in a browser, log in (or use an invite code), then start or
continue a game. There is nothing to install.

## Deploying

`deploy/compose.prod.yml` runs Postgres, the API, the worker and Caddy (automatic
HTTPS). See [docs/deploy.md](docs/deploy.md) for setup, backups and the alternatives
(Cloudflare Tunnel, Tailscale).

## Pictures

With an NVIDIA GPU, TaleWeaver draws its people, places, creatures and items with a local
ComfyUI (SDXL), each pack in its own art style:
`docker compose -f deploy/compose.yml --profile images up -d --build`, with
`TALEWEAVER_IMAGES_URL=http://comfyui:8188` in `.env`. The GPU can also be on another
machine, reached over Tailscale. See "Pictures" in [docs/deploy.md](docs/deploy.md).

## Tests

```bash
uv run pytest -q                                # everything (needs Docker), the web client's too
uv run pytest -q -m "not docker and not slow"   # the quick loop
npm --prefix web test                           # the web client's unit tests alone
```

The design lives in `docs/superpowers/specs/`, and the build plans are in
`docs/superpowers/plans/`.
