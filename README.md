# TaleWeaver

A tabletop role-playing game with an AI game master, hosted on a server and played from
a terminal client. A strict rules engine decides every roll, and the model narrates.

## Quick start (development)

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync
cp .env.example .env                                  # dev defaults; edit for real use
docker compose -f deploy/compose.yml up -d --build    # Postgres + the API on localhost:8000
uv run taleweaver ping http://localhost:8000
# Connected to TaleWeaver 0.1.0 (protocol 1.8, database ok).
```

## Playing

Install [uv](https://docs.astral.sh/uv/), then the client from your server:

```bash
uv tool install taleweaver --index https://<your server>/client/simple/
taleweaver          # log in, pick or start a game, play
taleweaver update   # after the server is updated
```

## Deploying

`deploy/compose.prod.yml` runs Postgres, the API, the worker and Caddy (automatic
HTTPS). See [docs/deploy.md](docs/deploy.md) for setup, backups and the alternatives
(Cloudflare Tunnel, Tailscale).

## Tests

```bash
uv run pytest -q                                # everything (needs Docker)
uv run pytest -q -m "not docker and not slow"   # the quick loop
```

The design lives in `docs/superpowers/specs/`, and the build plans are in
`docs/superpowers/plans/`.
