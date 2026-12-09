<p align="center">
  <img src="docs/assets/banner.svg" alt="TaleWeaver: a tabletop RPG with an AI game master" width="100%">
</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-d1a24a?style=flat-square&labelColor=13110d">
  <img alt="React 19 and TypeScript" src="https://img.shields.io/badge/web-React%2019%20%C2%B7%20TypeScript-d1a24a?style=flat-square&labelColor=13110d">
  <img alt="FastAPI and Postgres" src="https://img.shields.io/badge/server-FastAPI%20%C2%B7%20Postgres%20%2B%20pgvector-d1a24a?style=flat-square&labelColor=13110d">
  <img alt="Anthropic, OpenAI or a local model" src="https://img.shields.io/badge/GM-Anthropic%20%C2%B7%20OpenAI%20%C2%B7%20local-d1a24a?style=flat-square&labelColor=13110d">
  <img alt="ComfyUI pictures" src="https://img.shields.io/badge/pictures-ComfyUI%20%C2%B7%20SDXL-d1a24a?style=flat-square&labelColor=13110d">
</p>

<p align="center">
  <b>A game master that never forgets, never cheats, and is ready at three in the morning.</b><br>
  TaleWeaver hosts tabletop role-playing games in the browser. A strict rules engine settles
  every roll, every blow and every coin, and the model plans the scene and tells it.
</p>

<p align="center">
  <a href="#-features">Features</a> ·
  <a href="#-a-look-around">A look around</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-pictures">Pictures</a> ·
  <a href="#-a-local-model">A local model</a> ·
  <a href="#-deploying">Deploying</a> ·
  <a href="#-how-it-works">How it works</a> ·
  <a href="#-development">Development</a>
</p>

---

## ✦ Features

<table>
<tr>
<td width="50%" valign="top">

**🎲 Fair play: the rules decide, the model narrates**<br>
Every turn runs **decide → resolve → narrate → record**. The model proposes typed
operations (checks, payments, items, quests, fights), and the rules engine validates and
applies each one with the game's seeded dice. The narrator only describes outcomes that
are already settled, and `/retry` retells a turn without rerolling it. Every roll shows
its dice: the face, each bonus, the total against the difficulty.

**🍀 Luck and fate**<br>
Three points of luck, and a night's rest brings one back. Spend one on the next roll to
roll twice and keep the better, or on `/fate` to make a small detail true ("the ferryman
owes me a favour"). The GM may refuse a fate that breaks the story, and then the point
is kept.

**⚔️ Tactical fights**<br>
A fight opens on a preview of the danger. Meet it head on, try to talk the foes down, or
slip away; the preview shows who would try and their chance. A failed try lets the foes
strike first. In the fight itself come a turn-order timeline and foe cards. You give
every party member's orders, and a tactician model plays the bosses. After a win come a
loot screen and a narrated aftermath.

**🛒 Shops worth haggling in**<br>
Wares and your bag sit side by side. Fill a basket of buys and sells, compare an item
against what someone wears, and haggle once a day with each merchant. One payment settles
the whole basket.

**🛡️ Gear, levels and camp**<br>
Gear has slots for the whole party. On level-up you stage points, see a preview, then
save. In camp you see HP, XP and unspent points at a glance, and the GM judges your rest.

</td>
<td width="50%" valign="top">

**🗺️ A story you can see**<br>
A banner shows where the party is and the time of day, and people who speak have their
portrait beside their words. Quests list their steps as the party learns them. Factions
keep a standing with the party, and their members treat you a step closer to it, down to
the prices in their shops.

**🧠 A GM with a memory**<br>
A memory keeper condenses the story as you play, searched with pgvector embeddings, and
every session opens with a *"Previously…"* recap. Secrets stay hidden from the journal,
codex and searches until they're revealed, and a secret's name never reaches the player,
however they ask.

**🖼️ Pictures in one house style**<br>
Heroes, people, places, creatures and items are drawn on demand by a local ComfyUI
(SDXL). Each pack sets its own art style. A picture stays the same once it is made, and
an admin can make a whole pack's pictures in one batch.

**📜 Content packs**<br>
Two packs are built in: Warhammer Fantasy and The Witcher. Packs are YAML (careers,
monsters, items, abilities, setting, art style), versioned and published from the admin
panel, where each pack, and each draft before it's published, can be browsed entry by
entry. A converter brings over InfinityRoll packs.

**🏰 Built to host**<br>
Many players, one game each, with invite codes and daily and monthly budgets per player.
An admin panel manages users, games, packs, settings, models and pictures. Its read-only data
browser searches every table, narrows it to one game, and opens turns and sheets as cards.
`/test` mode loads fixed scenarios without spending a cent on a model. The GM runs on
Anthropic, OpenAI or a free model on your own GPU (Ollama), picked from a list per server
or per game, and an admin can switch a game's models mid-play with `/model`.

</td>
</tr>
</table>

You can also set the narration language, turn suggested moves on or off, choose how often
to roll, and play with permadeath. Typed commands cover the rest: `/journal`, `/codex`,
`/places`, `/recall`, `/find`, `/note`, `/sheet`, `/party`, `/luck`, `/fate`, `/cost` and
more (`/help` lists them all).

## ✦ A look around

> The pictures in these screenshots were drawn live by ComfyUI (SDXL base) in the
> Warhammer Fantasy pack's style. Without an image service, each portrait is a sigil.

<table>
<tr>
<td colspan="2"><img src="docs/screenshots/story.png" alt="The story under a banner of Wendt: a lucky roll with its two dice, a new quest and its steps, the ferryman's portrait beside his words, a twist of fate, and the journal's quests and standing"></td>
</tr>
<tr>
<td colspan="2" align="center"><b>The story</b>: the place and the hour on a banner, every roll's dice (two with luck, the better kept), portraits beside dialogue, a twist of fate, and the journal with a quest's steps and the party's standing</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/fight-approach.png" alt="Before a fight: the danger, and fight, talk them down or slip away with each one's chance"></td>
<td width="50%"><img src="docs/screenshots/fight.png" alt="A fight: a party of three against four goblins, with the turn order and the actions"></td>
</tr>
<tr>
<td align="center"><b>Meeting a fight</b>: how dangerous it looks, and the odds to fight, talk them down or slip away</td>
<td align="center"><b>A fight</b>: the turn order, foe cards, and orders for each member of the party</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/shop.png" alt="A shop: wares, the party's bag, a basket and haggling"></td>
<td width="50%"><img src="docs/screenshots/level-up.png" alt="Level up: a point staged on Might, previewed before saving"></td>
</tr>
<tr>
<td align="center"><b>The shop</b>: wares beside the bag, a basket and one haggle a day</td>
<td align="center"><b>Level up</b>: stage points, preview the change, then save</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/gear.png" alt="Gear: worn slots, the party bag, and a comparison card"></td>
<td width="50%"><img src="docs/screenshots/camp.png" alt="Camp: the party's HP, XP and unspent points"></td>
</tr>
<tr>
<td align="center"><b>Gear</b>: what's worn, what's in the bag, and how a swap changes things</td>
<td align="center"><b>Camp</b>: the party at a glance, with gear and level-up a click away</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/spoils.png" alt="Spoils after a won fight"></td>
<td width="50%"><img src="docs/screenshots/new-game.png" alt="Starting a new game: pack, class, hero name and options"></td>
</tr>
<tr>
<td align="center"><b>Spoils</b>: what the fight left behind</td>
<td align="center"><b>A new game</b>: pack, class, hero, premise and options</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/admin.png" alt="The admin dashboard"></td>
<td width="50%"><img src="docs/screenshots/admin-pictures.png" alt="The admin's picture gallery for a pack"></td>
</tr>
<tr>
<td align="center"><b>Admin dashboard</b>: players, spend, jobs and the image service</td>
<td align="center"><b>Pack gallery</b>: every picture in the pack's style, filtered by kind and state, each one a click from a remake</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/admin-pack.png" alt="A pack in the admin: entry counts, the setting, the version and its art style"></td>
<td width="50%"><img src="docs/screenshots/admin-data.png" alt="The admin's data browser: every table, grouped and counted"></td>
</tr>
<tr>
<td align="center"><b>A pack</b>: what's in it, what the GM is told, and the style its pictures are drawn in</td>
<td align="center"><b>Data</b>: every table, grouped by what it holds, with its row count</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/admin-data-table.png" alt="One game's story blocks in the data browser, searchable and ordered"></td>
<td width="50%"><img src="docs/screenshots/admin-data-cards.png" alt="Turns in the data browser as cards, with their plans and results whole"></td>
</tr>
<tr>
<td align="center"><b>A table</b>: one game's story, newest first, with each game named by its title</td>
<td align="center"><b>Cards</b>: turns found by a word, with their plans and results in full</td>
</tr>
</table>

## ✦ Quick start

All it needs is Docker. Pictures and a local model also need an NVIDIA GPU with the
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/).

```bash
cp .env.example .env   # then set the admin's password, and the GM (below)
```

Then start it, with what you want:

```bash
# The game. The GM runs on a cloud key in .env:
#   TALEWEAVER_LLM_PROVIDER=openai and TALEWEAVER_OPENAI_API_KEY (or the Anthropic ones)
docker compose -f deploy/compose.yml up -d --build

# + pictures, drawn by ComfyUI on your GPU.     In .env: TALEWEAVER_IMAGES_URL=http://comfyui:8188
docker compose -f deploy/compose.yml --profile images up -d --build

# + a local model (Ollama), free to play.       In .env: TALEWEAVER_LOCAL_URL=http://ollama:11434/v1
docker compose -f deploy/compose.yml --profile local up -d --build

# both
docker compose -f deploy/compose.yml --profile images --profile local up -d --build

# stop everything (games, packs and models stay in Docker volumes)
docker compose -f deploy/compose.yml --profile images --profile local down
```

Open **http://localhost:8000** and log in as the admin from `.env`; the admin panel is at
`/admin`. With no GM at all, `/test` mode still loads every screen with fixed scenarios.

- **Phones and laptops on your Wi-Fi:** add `-f deploy/compose.lan.yml` after
  `-f deploy/compose.yml` and open `http://<this machine's address>:8000`
  ([on your home network](docs/deploy.md#on-your-home-network)).
- **After `git pull`:** run the same `up` command again; it rebuilds what changed.
- **Logs:** `docker compose -f deploy/compose.yml logs -f api` (or `worker`, `ollama`,
  `comfyui`).
- **A public server** with HTTPS uses `deploy/compose.prod.yml`: see
  [Deploying](#-deploying).

## ✦ Pictures

With an NVIDIA GPU, TaleWeaver draws its world with a local
[ComfyUI](https://github.com/comfyanonymous/ComfyUI) running SDXL:

```bash
# in .env: TALEWEAVER_IMAGES_URL=http://comfyui:8188
docker compose -f deploy/compose.yml --profile images up -d --build
```

- **On demand.** A picture is queued the first time someone needs it, and it fades in
  over the sigil once it's ready. Nothing is drawn up front.
- **One style per pack.** The `art:` section of `pack.yml` sets the style, the things to
  avoid, and the framing for each kind (person, creature, place, faction, item, class).
- **Stable.** A picture is keyed by what it shows and seeded from that key, so the same
  wolf looks the same in every fight, until an admin remakes it.
- **The admin decides.** For each pack the admin can make everything that's missing,
  remake pictures drawn in an older style, retry failures, or stop the queue. The gallery
  is under **Admin → Packs → a pack → Picture gallery**, shown once an image service is
  configured.
- **Preview before drawing.** Every pack entry's page in the admin shows the exact prompt
  it would be drawn from, in that version's style, so a draft's new style can be checked
  before it's published.
- **Kept clean.** A game's people, places and heroes are named by its GM and its players,
  so a subject with explicit words is never drawn, and every picture avoids the server's
  own list as well as the pack's.
- **A GPU at home, a server elsewhere.** A cheap hosted server can use your own GPU over
  Tailscale. See [Pictures in docs/deploy.md](docs/deploy.md#pictures).

## ✦ A local model

The GM can run on a model on your own GPU, through [Ollama](https://ollama.com): free to
play, and nothing leaves the machine. The `local` profile starts Ollama and pulls
`qwen3:4b` on its first start (see the commands above).

- **Pick per game, or for the server.** In the admin panel, Settings → Models and each
  game's "Models for this game" are lists of the models the server offers, grouped by
  provider: the local ones pulled into Ollama, and the cloud models of each provider set
  up. An admin can also switch a game while playing: `/model local/qwen3:4b`,
  `/model local/qwen3:4b gpt-6-luna` (local main, cloud cheap), `/model reset`.
- **Smaller, so plainer.** The rules engine still settles every roll, but a 4B–8B model
  tells a plainer story and follows the GM's rules less well than a cloud one. Try both
  in a game and compare, or run the [bench](docs/bench.md) (`--provider local`).
- **Speed.** Set `TALEWEAVER_LOCAL_REASONING_EFFORT=none`: Qwen3's thinking makes turns
  about ten times slower. The GPU is shared with ComfyUI; on an 8 GB card, stop one of
  them for faster turns.
- **A GPU at home, a server elsewhere** works over Tailscale, as for pictures. See
  [A local model in docs/deploy.md](docs/deploy.md#a-local-model).

## ✦ Deploying

`deploy/compose.prod.yml` runs Postgres, the API, the worker and Caddy, which provides
HTTPS automatically. [docs/deploy.md](docs/deploy.md) covers:

- configuring and starting the server
- invite codes for players
- updates
- nightly backups and restores
- other ways to reach the server: Cloudflare Tunnel or Tailscale
- a local model on your own GPU (Ollama), free to play

To compare models on cost, speed and reliability before choosing one, see the GM bench
in [docs/bench.md](docs/bench.md).

## ✦ How it works

```mermaid
flowchart LR
    B["🌐 Browser<br/>React · TypeScript"] -- "REST + WebSocket" --> API
    subgraph S["taleweaver-server"]
        API["entrypoints<br/>API · admin · worker"] --> APP["application<br/>the GM brain · fights · trade · pictures"]
        APP --> DOM["domain<br/>models · ports"]
        ADP["adapters<br/>db · llm · images · embeddings"] --> APP
    end
    APP --> ENG["taleweaver-engine<br/>pure rules · seeded dice"]
    API --> PROTO["taleweaver-protocol<br/>wire messages"]
    ADP --> PG[("Postgres<br/>+ pgvector")]
    ADP --> LLM["Anthropic / OpenAI / local"]
    ADP --> COMFY["ComfyUI · SDXL"]
```

| Part | What it is |
|---|---|
| `packages/protocol` | Wire messages and view models (pydantic only). The web client's TypeScript types are generated from it. |
| `packages/engine` | The pure rules: dice, checks, combat, economy, levelling, packs. No I/O. |
| `packages/server` | FastAPI, SQLAlchemy and the GM brain, in strict layers: `domain ← application ← adapters ← entrypoints`. |
| `web/` | The browser client, which the server serves at `/`. |
| `deploy/` | Compose files for dev, production (Caddy) and the smoke test; Dockerfiles; backup and restore scripts. |
| `tools/` | The protocol generator, the model bench and the InfinityRoll pack converter. |
| `docs/` | [Deployment](docs/deploy.md), [the model bench](docs/bench.md), and these screenshots. |

Tests enforce the layering: import-linter contracts, and a confinement table that says
which modules may import which library (only the dice may touch `random`).

## ✦ Development

You need [uv](https://docs.astral.sh/uv/), Node 22 and Docker.

```bash
uv sync                                         # the Python workspace and dev tools
(cd web && npm ci && npx playwright install chromium)  # the web client's tools
npm --prefix web run dev                        # live-reload web client on :5173, API proxied to :8000
uv run pytest -q                                # the whole gate: tests, Postgres, ruff, mypy, contracts, web
uv run pytest -q -m "not docker and not slow"   # the quick loop
npm --prefix web test                           # the web client's unit tests alone
uv run ruff format && uv run ruff check --fix   # tidy up
uv run python tools/gen_web_protocol.py         # after changing the protocol package
```

The full gate needs Docker, because it starts Postgres with testcontainers. It also runs
the Playwright journeys against a server with in-memory storage and a scripted GM. No test
ever calls a real model. The opt-in live tests (`-m live`) are described in
[CLAUDE.md](CLAUDE.md).
