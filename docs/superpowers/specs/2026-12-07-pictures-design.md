# Pictures: generated art for heroes, people, places, monsters and items

Status: draft for the owner's approval (2026-12-07). The owner chose when pictures are made,
that each pack defines its art style, where the generator runs (this laptop for now, a hosted
server later) and approach A (ComfyUI). Decisions marked *designer's call* are the designer's,
for the owner to check.

## 1. Intent

Things in a TaleWeaver game get a picture: the hero and party, the people and places the GM
invents, the monsters the party fights, the items they buy, find and wear, and the callings
offered on the new-game page. Pictures come from an image model running locally (on the
owner's GPU), never from a paid service.

Two rules from the owner shape everything:

- **A picture, once made, stays.** A Halberd looks the same every time it appears, in every
  game; a monster and a character keep their face.
- **A pack defines one art style**, so everything from that pack (and everything the GM
  invents in a game of that pack) looks like it belongs together.

Why: the browser client (plan 15) left framed portrait slots, showing monogram sigils for
now. The owner wants the world to be seen, not only read.

### Goals

- Pictures for: the hero and party members, GM people, places and factions, creatures,
  items, and archetypes (callings).
- Made on demand, the first time something needs one. Play never waits: the sigil shows
  until the picture is ready, then the picture replaces it.
- An admin can make all of a pack's missing pictures with one button, see the progress, and
  stop it.
- Each pack's `pack.yml` carries its art style. The two built-in packs ship with one each.
- Works the same whether the image generator is on this laptop, elsewhere on the network,
  or reached from a hosted server through a private tunnel.
- With no generator configured, nothing changes: sigils as today, no jobs, no errors.

### Non-goals

- Pictures for abilities, skills, statuses, threads and quests.
- A rented, pay-per-second GPU service (RunPod and the like). The generator sits behind a
  port, so its adapter can come later, but none is built now.
- Pre-generating art at build time or shipping art in the repo or the image.
- Letting players regenerate or upload pictures. Only admins can remake one.
- Pictures that change as the story changes (a wounded hero, a burned village). A picture
  is made once from what was known then.
- Consistency of a face across different pictures (scenes, poses). One subject, one picture.
- A style editor or live style preview in the admin panel. A style is changed by uploading
  a new pack version; ComfyUI's own page is the place to experiment.

### Anti-goals

- A picture that leaks a secret. A secret entity gets no picture until it is revealed, and a
  prompt is built only from what the player can already read about it.
- Play that blocks, slows or fails because the generator is slow, busy, switched off or
  broken.
- A batch job that starves play: on-demand pictures, memory passes and recaps always run
  before batch pictures.
- A picture silently replaced: a picture changes only when an admin remakes it.
- Tests that call a real image model.

## 2. Approaches considered

- **A. ComfyUI as a separate service (picked by the owner).** The worker sends ComfyUI a
  workflow (a JSON graph kept in the repo), waits, and downloads the result. The pros:
  ComfyUI is mature and handles 8 GB GPUs well; models change without code; its web page
  doubles as a place to try styles. The cons: a clunky API (submit, poll, fetch) and a large
  image (about 10 GB with a model).
- **B. A small service of our own** (diffusers + SDXL behind one endpoint). Its API is simpler,
  but we would own the GPU and PyTorch stack, every model change would be code, and there
  would be no page for trying styles.
- **Rejected: generating inside the TaleWeaver server.** It would put PyTorch and the GPU
  into the API and worker processes. That breaks the rule that the outside world sits
  behind adapters, and the server could no longer run on a host without a GPU.

## 3. Where the generator runs

The server only needs the generator's address (`TALEWEAVER_IMAGES_URL`) and, optionally, a
token (`TALEWEAVER_IMAGES_TOKEN`, a `SecretStr`, sent as `Authorization: Bearer`). ComfyUI
has no authentication of its own; the token is for a reverse proxy in front of it.

- **Now (dev and home):** a `comfyui` service in `deploy/compose.yml`, under the compose
  profile `images` so machines without a GPU skip it. It gets the GPU through the NVIDIA
  runtime (already installed here), and its models live in a named volume. The worker
  reaches it at `http://comfyui:8188`.
- **Hosted, GPU at home:** TaleWeaver on a VPS reaches ComfyUI on the laptop through a
  private network (Tailscale). No port is opened to the internet. `docs/deploy.md` gets a
  section on this. While the laptop is off, jobs wait (Section 6) and players see sigils.
- **Hosted, rented GPU:** later, as a second adapter (a non-goal for now).

*Designer's calls:*
- ComfyUI runs from our own small Dockerfile (`deploy/comfyui.Dockerfile`), pinned to one
  ComfyUI release, not from a third-party image.
- The default model is SDXL base 1.0. On first start, a script downloads it into the volume
  if it is missing.
- Any other SDXL checkpoint an admin puts into the volume can be chosen with
  `TALEWEAVER_IMAGES_CHECKPOINT`.

## 4. The art style, in the pack

`pack.yml` gains an optional `art` section:

```yaml
art:
  style: oil painting, muted earth tones, heavy chiaroscuro, grim Old World woodcut feel
  avoid: text, watermark, signature, modern objects, photograph, nudity, blurry
  framing:          # optional; each kind's default is below
    person: head-and-shoulders portrait of {subject}, looking at the viewer
    creature: full-body view of {subject}, in its natural surroundings
    place: wide establishing view of {subject}
    faction: heraldic banner or emblem of {subject}
    item: "{subject}, alone, centered on a plain parchment background"
    archetype: full-body portrait of a {subject}, in their working clothes and gear
```

- **Inheritance:** like `currency`, the last pack in an `extends` chain that sets `art` wins,
  and inside it each `framing` kind falls back to the default.
- **Which revision's style:** always the pack's **latest published** revision, for pack
  pictures and game pictures alike, even when a game is pinned to an older revision. The
  style describes the pack as it stands now: one look for everything, and "older style"
  means just one thing. The game row doesn't store `art`. *(designer's call)*
- **No `art` anywhere in the chain:** a built-in neutral style (painted fantasy illustration)
  applies.
- **The prompt** is `framing(kind)` with `{subject}` filled in, then `style`; the negative
  prompt is `avoid`. `{subject}` is the name plus a short description (rules in Section 5).
  No language model writes prompts: it would cost money and make pictures depend on a
  model's mood. *(designer's call)*
- **Style changes:** every stored picture records a hash of the style it was made with
  (`style`, `avoid`, the kind's framing). When a new pack version changes the style, older
  pictures stay but are counted as "older style" in the admin panel, which can remake them
  (Section 7).
- **Both built-in packs get an `art` section** written with care: Warhammer grim and painterly,
  the Witcher muted and naturalistic. *(designer's call; the owner can tune the words)*

## 5. What gets a picture, and its key

A picture's **key** says what it shows. The key makes the picture stable: one key, one
picture, forever, until an admin remakes it.

| Subject | Kind | Key | Subject text |
|---|---|---|---|
| A pack's creature | creature | `pack/<pack>/creature/<id>` | name, description |
| A pack's item | item | `pack/<pack>/item/<id>` | name, description, or its slot and type when it has none |
| A pack's archetype | archetype | `pack/<pack>/archetype/<id>` | name |
| A creature or item the GM generated in a game | creature / item | `game/<game>/<kind>/<id>` | as above |
| The hero, a party member | person | `game/<game>/member/<id>` | name, archetype name, worn armor and main weapon |
| A GM person, place, faction | person / place / faction | `game/<game>/entity/<id>` | name, summary |

- **Which words:** a pack picture asked for from a game takes its subject text from that
  game's copy of the content (an entry dropped in a later revision still gets its picture).
  A batch takes it from the latest published revision. Text that changed between revisions
  only matters for the first picture made, since the picture then stays.
  *(designer's call)*
- **Which pack:** `<pack>` is the game's own pack (the end of its chain), and for pack
  pages it is that pack. A pack that extends another therefore has its own pictures, in its
  own style. *(designer's call: simpler than tracking which ancestor an entry came from, and
  right, because the style belongs to the chain's end.)*
- **Who it belongs to:** pack pictures are shared by every game of that pack. Game pictures
  belong to that game and are deleted with it.
- **Recruited members:** a party member who was a GM person (an entity with a sheet) uses
  the entity's picture, not a new one.
- **Secrets:** a secret entity has no picture key until it is revealed. Subject text uses
  only what the player can read in the codex: name and summary, never secret facts.
- **Sizes** *(designer's call)*, the SDXL sizes nearest each framing:
  - person, creature, archetype: 832×1216 portrait
  - place: 1216×832 landscape
  - item, faction: 1024×1024 square

  Stored as WebP (quality about 85), roughly 100–200 KB each.
- **Seed:** taken from the key (a stable hash), plus the remake count. The same key and
  style give the same picture.

## 6. Making a picture

- **A port, `ImageGenerator`** (domain):
  `generate(prompt, negative, width, height, seed) -> bytes`. It raises
  `ImagesUnavailable` when the service can't be reached and `ImageFailed` when it answers
  with an error.
- **The adapter, `adapters/images/comfyui.py`:**
  - fills the workflow template `adapters/images/workflow.json` (checkpoint, prompts, size,
    seed; steps and sampler are fixed in the template), posts it to `/prompt`, and polls
    `/history/<id>`
  - **Timeouts:** waiting in ComfyUI's queue behind other work (the owner trying styles on
    its page, say) has no time limit, because that's a busy generator, not a broken one.
    Once our prompt starts running, it has about 3 minutes, enough for a first model load.
    If it runs past that, the adapter removes the prompt from ComfyUI (`/queue` delete,
    `/interrupt` if it's ours that's running) and raises `ImageFailed`.
    *(designer's call)*
  - A connection that fails or drops at any point (a laptop gone to sleep) raises
    `ImagesUnavailable`.
  - fetches the image from `/view` and converts it to WebP with Pillow
  - uses httpx
  - new confinement rows: `httpx` and `PIL` only in `taleweaver_server.adapters.images`
- **A fake generator** for tests returns a tiny valid image whose bytes depend on the
  prompt and seed, so tests can tell pictures apart.
- **A job kind `picture`:**
  - **Fields:** key `<picture key>`; `game_id` set for game pictures and `None` for pack
    pictures; the payload holds what's needed to build the prompt at run time.
  - **What it does:** the handler builds the prompt, calls the generator, and stores the
    picture.
  - **When ComfyUI can't be reached:** the handler raises `Postpone` 10 minutes ahead, so no
    attempt is used. This way a laptop that's switched off delays pictures but doesn't lose
    them.
  - **When ComfyUI answers with an error:** the job retries as jobs already do, then gives
    up. A picture that has given up is not asked for again until an admin remakes it or
    clears its failures.
- **A worker of their own** *(designer's call)*:
  - Picture jobs run in a separate worker process, so a 15-second picture (or a 3-minute
    timeout) never holds up a memory pass or a recap.
  - `claim` takes an optional set of job kinds, and the worker gets a `--kinds` option.
  - Compose runs the existing `worker` with `--kinds memory_pass,embed,recap`, plus a
    `picture-worker` with `--kinds picture`, both from the same image. With no
    `--kinds`, a worker takes every kind, as today.
  - When a job raises `ImagesUnavailable`, the picture worker also stops claiming for 10
    minutes, instead of trying each queued job against a generator that's down.
- **Priority:** the jobs table gains a `priority` column (lower runs first). Batch pictures
  get 10; everything else keeps 0. `claim` orders by priority, then `run_after`, so a
  player's on-demand picture goes ahead of a batch.
- **When a job is queued:**
  - **when it is needed:** a picture URL is requested and no picture exists yet (below)
  - **ahead of time:** a game is created (the hero), a member joins, or the GM adds or
    reveals a person, place or faction. These pictures are probably wanted soon, so they're
    queued without waiting for a view. *(designer's call)*
  - **batch:** by an admin (Section 7)
  - Duplicates are harmless: the job queue already keeps one unfinished job per
    (kind, game, key).
- **Storage:** a new `pictures` table:
  - key (primary)
  - `pack_id` or `game_id` (exactly one; game rows cascade on game delete)
  - kind
  - subject id
  - prompt and negative (kept for the admin)
  - style hash
  - seed
  - remake count
  - checkpoint name
  - WebP bytes
  - width and height
  - `created_at`

  A `PictureRepository` port sits on the unit of work. Pack rows key on the pack id, not a
  pack version, so publishing a new revision keeps the art.
- **Settings:**
  - `TALEWEAVER_IMAGES_URL` (unset turns the feature off)
  - `TALEWEAVER_IMAGES_TOKEN`
  - `TALEWEAVER_IMAGES_CHECKPOINT`
  - All three go in `.env.example` and both compose services. The URL is checked to be an
    http(s) address at startup.

## 7. Admin panel

- **Pack page** (`/admin/packs/<id>`): a Pictures card.
  - **Counts by kind:** made, missing, older style, failed. For example: "Creatures: 112 of
    471, 3 failed".
  - **Buttons:**
    - "Make missing pictures": queues a batch job for every creature, item and archetype in
      the published pack that has no picture and no unfinished job.
    - "Remake older-style pictures": queues a batch remake for each picture whose style
      hash differs.
    - "Try failed again": queues every picture of the pack that gave up.
    - "Stop": removes this pack's queued batch jobs. Running ones finish.
  - **Progress:** the counts reload with the page.
  - Every button is audited like other admin actions.
- **Pack pictures page** (`/admin/packs/<id>/pictures`):
  - a grid of the pack's pictures, filterable by kind and by state (made, missing, failed,
    older style)
  - each shows the name, its prompt on hover, and a "Remake" button (remake count + 1, so
    a new seed, queued at priority 0)
  - a missing or failed one has "Make"
- **Game page** (admin): the game's pictures in a small grid with "Remake".
- **Dashboard:** the image service's state: configured or not, reachable or not (checked on
  page load with a short timeout), and how many picture jobs are queued.

## 8. Serving pictures and the web client

- **Endpoints**, both behind the login cookie like the rest of `/api/v1`:
  - `GET /api/v1/packs/<pack>/pictures/<kind>/<id>`: any logged-in user
  - `GET /api/v1/games/<game>/pictures/<kind>/<id>`: the game's owner, or an admin
- **What they answer:**
  - **200** with the WebP, an `ETag` (style hash + remake count) and
    `Cache-Control: private, no-cache`, so the browser revalidates cheaply and a remake
    shows up.
  - **202** while the picture isn't made yet. The same request queues it when no job is
    unfinished, after checking that the subject exists (a pack entry, a known non-secret
    entity, a member). The answer carries `Retry-After: 5`.
  - **404** when the subject doesn't exist or is secret, when the picture failed, or when
    pictures are off.
- **On the wire:** views carry a `picture` path ("" when pictures are off or the subject
  has none):
  - `FightCombatant`, `ShopLine`, `GearLine`, `WornLine`, `LootItem`, `CampMember`
  - `Panel` (the codex entry of a person, place or faction, and `look` at an item)
  - `StatusLine` (`hero_picture`, `place_picture`)
  - `ArchetypeInfo`
  - `GameSummary` (`hero_picture`)

  Protocol version 1.11. The fields default to "", so older clients are unaffected.
- **A `<Picture>` component** replaces `<Sigil>` wherever a picture path is given:
  - It shows the sigil while it waits.
  - It fetches the picture; on 202 it waits as told and tries again (giving up after about
    3 minutes, silently).
  - When the picture arrives, it fades in.
  - Its frame and cropping keep each layout's size: a round crop for small portraits, the
    full picture in detail cards.
- **Where pictures show:**
  - Games list: the hero.
  - Side panel: the party portraits, plus a banner of the current place.
  - Fight: the combatants.
  - Camp: the members.
  - Shop, gear and loot: an item thumbnail in each row, and the full picture in the detail
    card.
  - The codex entry and `look` panels: a picture above the rows.
  - New game: the calling list and the chosen calling's details.

## 9. Testing

- **Unit tests with the fake generator:**
  - prompt building (framing, inheritance, defaults, subject text, secrets never used)
  - seed stability
  - the job handler: stores the picture; Postpone when unavailable; retries then gives up
    on an error
  - priority ordering in `claim`
  - the batch, remake and stop actions
  - the endpoints' 200/202/404 and their access rules
- **Postgres tests:** the `pictures` table, its cascade on game delete, and the `priority`
  column and claim order.
- **Architecture:** the confinement rows, plus `adapters.images` imported only from
  `entrypoints` wiring.
- **The ComfyUI adapter against a fake HTTP server** that follows ComfyUI's API: submit,
  history, view. It checks the filled workflow, polling, timeout, and conversion to WebP.
- **Web:**
  - unit tests for `<Picture>` (sigil, retry on 202, fade-in, giving up)
  - a browser journey: `tests/web_e2e_server.py` uses the fake generator, so pictures
    appear in the fight and the shop
- **An opt-in live test:** `TALEWEAVER_LIVE_COMFYUI=1 uv run pytest -m live` makes one
  picture with the real service.

## 10. Left to the builder

- The workflow's sampler, steps and CFG (start: about 25 steps, dpmpp_2m karras, CFG 6),
  within about 15 seconds a picture on an RTX 4060.
- How the subject text is shortened (aim: under about 60 words).
- The exact CSS for frames, crops and the fade.
- How the dashboard checks reachability (`/system_stats` is a good candidate).
- Splitting the work into plans and tasks.

## 11. Calls made by the designer (for the owner to check)

1. Pictures come only from the pack's style and the subject's own words. No language model
   writes prompts.
2. People and places the GM creates are queued as soon as they appear, not only when first
   viewed.
3. A pack that extends another has its own pictures in its own style, so they are not
   shared with its parent.
4. Players can't remake pictures. Admins can, one at a time or all of a pack's older-style
   pictures.
5. SDXL base 1.0 is the default model, at the sizes in Section 5, stored as WebP in Postgres.
6. ComfyUI runs from our own pinned Dockerfile, under a compose profile `images`.
7. When the generator can't be reached, picture jobs wait 10 minutes and try again without
   using up attempts. A laptop left off for a day just delays pictures.
8. The art style always comes from the pack's latest published revision, even for games
   pinned to an older one.
9. Pictures have their own worker process, so they never delay the GM's background work.
10. Waiting in ComfyUI's queue has no time limit. Only a picture that runs more than about
    3 minutes counts as a failure, and the pack page can retry all failed ones.
