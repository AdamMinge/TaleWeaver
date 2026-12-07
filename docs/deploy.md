# Deploying TaleWeaver

One host runs everything with Docker Compose: Postgres (with pgvector), the API, the
worker and Caddy, which gets and renews the HTTPS certificate on its own. Friends then
open your server's address in a browser and play: there is nothing to install.

## 1. The host

- Linux with Docker and the Compose plugin.
- A domain name pointing at the host (`tw.example.com`), and ports 80 and 443 open to
  the internet. (No public IP or open ports? See "Other ways to reach it" below.)

## 2. Configure

```bash
git clone <this repo> taleweaver && cd taleweaver
cp .env.example .env
```

Edit `.env`. For production you must set:

- `TALEWEAVER_DOMAIN`: the domain above.
- `POSTGRES_PASSWORD`: a long random password, and the same one inside
  `TALEWEAVER_DATABASE_URL`, whose host must be `db`:
  `postgresql+asyncpg://taleweaver:<password>@db:5432/taleweaver`
- `TALEWEAVER_TOKEN_SECRET`: at least 32 random characters (`openssl rand -hex 32`).
- `TALEWEAVER_ADMIN_USERNAME` and `TALEWEAVER_ADMIN_PASSWORD` (12+ characters): the first
  admin, created at start-up.
- `TALEWEAVER_ANTHROPIC_API_KEY` (or `TALEWEAVER_LLM_PROVIDER=openai` and
  `TALEWEAVER_OPENAI_API_KEY`): the game master's key.

The server refuses to start in production with a weak secret or admin password. Keep
`.env` private: it is never committed.

## 3. Start

```bash
docker compose --env-file .env -f deploy/compose.prod.yml up -d --build
```

The first start runs the database migrations, installs the built-in packs and creates the
admin. Check it from any machine: `curl https://tw.example.com/api/v1/health`.

- The game, for players: `https://tw.example.com`
- The admin panel: `https://tw.example.com/admin`

## 4. Players

Each friend opens `https://tw.example.com` in a browser (a recent Chrome, Firefox, Safari
or Edge; a window 900 pixels wide or more plays best). Invite codes come from the admin
panel (Users → Invite): on the login page, "I have an invite code" makes the account.
When the server is updated, an open game asks its player to reload the page.

## 5. Updating the server

```bash
git pull
docker compose --env-file .env -f deploy/compose.prod.yml up -d --build
```

Migrations run on start. The web client is built into the image, so players always get
the one released with this server.

Upgrading past the release that made Warhammer Fantasy the default pack: if you had
cleared the default pack before it, Warhammer Fantasy becomes the default once, at that
upgrade (older servers forgot a cleared default). Clear it again on the Packs page and
it stays cleared.

## 6. Backups

`deploy/backup.sh` writes a compressed `pg_dump` to `backups/` (override with
`BACKUP_DIR`), readable by your user only, and deletes dumps older than 14 days
(`KEEP_DAYS`). `backups/` is git-ignored. Run it once by hand first (it creates
`backups/` and shows that it works), then nightly with cron (`crontab -e`), adjusting the
path:

```cron
15 3 * * * /srv/taleweaver/deploy/backup.sh >> "$HOME/taleweaver-backup.log" 2>&1
```

Copy `backups/` off the host too (rsync, a cloud bucket): a backup on the same disk
doesn't survive the disk.

To restore, stop nothing yourself: `deploy/restore.sh backups/<file>.dump` asks for
confirmation, makes a safety dump of the current database, stops the api and worker,
replaces the database in one transaction (all or nothing), and starts them again even if
the restore fails. On start the api brings the restored database's migrations up to date.
Single games can also be exported from the admin panel (Games → Export JSON).

## Other ways to reach it

The Compose file is the same; only the front changes.

- **Cloudflare Tunnel** (a home server behind NAT, no open ports): run `cloudflared`
  with a tunnel whose public hostname points at `http://api:8000` on the Compose
  network (add a `cloudflared` service with `command: tunnel run` and the tunnel token
  in its own env file), and remove the `caddy` service: Cloudflare terminates HTTPS.
- **Tailscale** (every friend joins your tailnet): run `tailscale serve --https=443
  http://localhost:8000` on the host after publishing the api's port to `127.0.0.1`
  only, and remove the `caddy` service. Players use the `https://<host>.<tailnet>.ts.net`
  address.

Whatever sits in front must pass the browser's `Host` header through unchanged (the
Caddy setup here does; check a tunnel's settings, such as cloudflared's `httpHostHeader`,
which must stay unset): the game's WebSocket is accepted
only when the page's origin names the same host, so a proxy that rewrites `Host` makes
every game page fail to connect.

The production file sets `TALEWEAVER_FORWARDED_ALLOW_IPS: "*"` for the api, which is safe
only because nothing but the proxy can reach it (no port is published). If you publish
the api's port for a tunnel, change that line in `compose.prod.yml` to the proxy's
address (for Tailscale on the host, the Docker bridge gateway, usually `172.17.0.1`) so
the server sees the `https://` its players use (the login cookie is marked secure in
production either way).
