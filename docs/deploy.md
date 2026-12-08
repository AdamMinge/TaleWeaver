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

The API runs as one process, and must stay one: live game connections, the login
throttle and each player's hourly picture allowance live in its memory. Don't give the
`api` service more replicas or uvicorn more workers. A restart only resets the throttle
and the allowances. (The workers are different: their jobs are claimed in the database,
so more of them is fine.)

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

## Pictures

TaleWeaver can draw pictures of the hero and party, the people, places and factions the
GM brings in, creatures, items and callings, each in its pack's art style. They come
from [ComfyUI](https://github.com/Comfy-Org/ComfyUI) running SDXL on an NVIDIA GPU (8 GB
is enough). Pictures are optional: without them the game shows monograms.

Each picture is made once, the first time someone needs it, then kept: a sword looks the
same in every shop and every game. Play never waits for one; the picture replaces the
monogram when it's ready. An admin can also make all of a pack's pictures ahead of time
(Packs → a pack → Pictures → "Make missing pictures") and remake any one of them.

**On the machine that runs the game** (it has the GPU):

1. Install the NVIDIA driver and the NVIDIA Container Toolkit, so Docker can use the GPU
   (`docker run --rm --gpus all ubuntu nvidia-smi` prints the card).
2. In `.env`: `TALEWEAVER_IMAGES_URL=http://comfyui:8188`.
3. Start with the `images` profile:

   ```bash
   docker compose -f deploy/compose.yml --profile images up -d --build
   ```

   The profile adds `comfyui` (built from `deploy/comfyui.Dockerfile`; its first start
   downloads SDXL base, about 7 GB, into the `comfy-models` volume) and
   `picture-worker`, a worker that only makes pictures, so a slow picture never holds up
   memory passes and recaps.

**A hosted server, with the GPU elsewhere** (your own computer, say): run ComfyUI on the
GPU machine, with the same image or a native install, and let the server reach it
through [Tailscale](https://tailscale.com):

1. On the GPU machine:

   ```bash
   docker build -f deploy/comfyui.Dockerfile -t taleweaver-comfyui .
   docker run -d --gpus all --restart unless-stopped -p 127.0.0.1:8188:8188 \
     -v comfy-models:/models --name comfyui taleweaver-comfyui
   ```

2. Join both machines to your tailnet, then pass the tailnet's connections on to it
   (the setting survives restarts):

   ```bash
   sudo tailscale serve --bg --tcp 8188 tcp://127.0.0.1:8188
   ```

   ComfyUI has no password. Publishing it on `127.0.0.1` only keeps it off the café or
   home Wi-Fi: Docker's published ports bypass the firewall. Use Tailscale's ACLs to let
   only the server reach port 8188.
3. In the server's `.env`: `TALEWEAVER_IMAGES_URL=http://<gpu-machine>:8188` (its
   Tailscale name). If you put a proxy that checks a token in front of ComfyUI, set
   `TALEWEAVER_IMAGES_TOKEN` too: it is sent as a Bearer header.
4. Start the server with the profile:

   ```bash
   docker compose --env-file .env -f deploy/compose.prod.yml --profile images up -d --build
   ```

While the GPU machine is asleep or off, nothing breaks: pictures wait (the worker checks
again every ten minutes) and the game shows monograms. The admin dashboard says whether
the image service is reachable and how many pictures are queued.

**Style.** Each pack's `pack.yml` has an `art` section: `style` (words added to every
picture), `avoid` (the negative prompt) and an optional `framing` per kind, each with a
`{subject}` placeholder, for example `item: "{subject} on a plain cloth"`. Publishing a
pack with a new style leaves existing pictures alone. The admin's Pictures card counts
them as "older style" and can remake them.

**Another checkpoint.** Put any SDXL `.safetensors` file into the `comfy-models` volume's
`checkpoints/` folder and name it in `TALEWEAVER_IMAGES_CHECKPOINT`.

## On your home network

For playing at home with no domain and no HTTPS: the dev stack, opened to the other
devices on your Wi-Fi. `deploy/compose.lan.yml` publishes the api on every address of
the host instead of only `127.0.0.1`:

```bash
docker compose -f deploy/compose.yml -f deploy/compose.lan.yml up -d --build
# with pictures: add --profile images, and TALEWEAVER_IMAGES_URL=http://comfyui:8188 in .env
ip -4 addr show   # this machine's address on the Wi-Fi, such as 192.168.1.20
```

Players open `http://<that address>:8000` (the admin panel is at `/admin`). Nothing else
needs changing: outside production the login cookie works over plain http, and the
game's WebSocket accepts a page opened by the host's address, as it checks only that the
page and the server name the same host. The router may give the host another address
later; reserve one in its settings to keep the link.

- Only on a network you trust. Docker's published ports bypass the host's firewall (ufw
  doesn't block them), so anyone on the Wi-Fi reaches the login page, and plain http
  carries passwords unencrypted. On a café's or a hotel's Wi-Fi, or to play away from
  home, use Tailscale (below) instead.
- ComfyUI stays on `127.0.0.1`: it has no password, and only the picture worker, inside
  Docker, needs it.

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
