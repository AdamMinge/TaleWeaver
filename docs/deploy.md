# Deploying TaleWeaver

One host runs everything with Docker Compose: Postgres (with pgvector), the API, the
worker and Caddy, which gets and renews the HTTPS certificate on its own. Friends then
install the client from your server and play.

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
admin. Check it from any machine with the client: `taleweaver ping tw.example.com`.

- The admin panel: `https://tw.example.com/admin`
- The install page for players: `https://tw.example.com/client`

## 4. Players

Each friend installs [uv](https://docs.astral.sh/uv/) once, then:

```bash
uv tool install taleweaver --index https://tw.example.com/client/simple/
taleweaver
```

Invite codes come from the admin panel (Users → Invite). When the server is updated,
players run `taleweaver update` (on Windows, the client prints the one line to run after
closing it).

## 5. Updating the server

```bash
git pull
docker compose --env-file .env -f deploy/compose.prod.yml up -d --build
```

Migrations run on start. The client wheels are rebuilt into the image, so `/client`
always offers the client released with this server.

## 6. Backups

`deploy/backup.sh` writes a compressed `pg_dump` to `backups/` (override with
`BACKUP_DIR`) and deletes dumps older than 14 days (`KEEP_DAYS`). Run it nightly with
cron (`crontab -e`), adjusting the path:

```cron
15 3 * * * /srv/taleweaver/deploy/backup.sh >> /srv/taleweaver/backups/backup.log 2>&1
```

Copy `backups/` off the host too (rsync, a cloud bucket): a backup on the same disk
doesn't survive the disk.

To restore, stop nothing yourself: `deploy/restore.sh backups/<file>.dump` asks for
confirmation, stops the api and worker, replaces the database, and starts them again.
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

In both cases keep `TALEWEAVER_FORWARDED_ALLOW_IPS` limited to the proxy that reaches the
API, so the `/client` page shows the right `https://` install line.
