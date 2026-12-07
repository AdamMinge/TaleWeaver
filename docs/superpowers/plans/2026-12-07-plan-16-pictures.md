# Plan 16: Review fixes and generated pictures

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the review's findings, then give heroes, party members, GM people, places,
factions, creatures, items and archetypes stable, pack-styled pictures made by a local
ComfyUI.

**Architecture:**
- The pack's `art` section resolves along its chain like `currency`.
- A pure prompt builder turns style plus subject into a request.
- A `picture` job, run by its own worker, calls an `ImageGenerator` port (ComfyUI adapter,
  fake in tests) and stores WebP bytes in a `pictures` table, keyed by what the picture
  shows.
- The API serves a picture or answers 202 and queues it. Views carry picture paths; the web
  client's `<Picture>` shows the sigil until the picture arrives.
- The admin panel batches, remakes, retries and stops.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy Core + Alembic, httpx, Pillow, ComfyUI
(Docker, NVIDIA runtime), React 19 + Vitest + Playwright.

**Spec:** `docs/superpowers/specs/2026-12-07-pictures-design.md`

## Global Constraints

- Layers `domain ← application ← adapters ← entrypoints`. Library imports are allowed only
  where a row in `tests/confinement.py` `RULES` permits them: add rows, never exceptions.
- New confinement rows: `httpx` and `PIL` only in `taleweaver_server.adapters.images`.
- Tests never call a real model. Live ComfyUI is opt-in:
  `TALEWEAVER_LIVE_COMFYUI=1 uv run pytest -m live`.
- Settings: `TALEWEAVER_IMAGES_URL` (unset: pictures off), `TALEWEAVER_IMAGES_TOKEN`
  (`SecretStr`, sent as `Authorization: Bearer`), `TALEWEAVER_IMAGES_CHECKPOINT`
  (default `sd_xl_base_1.0.safetensors`). Errors name settings, never values.
- Picture keys:
  - pack content: `pack/<pack>/<creature|item|archetype>/<id>`
  - game content and characters: `game/<game>/<creature|item>/<id>`,
    `game/<game>/member/<id>`, `game/<game>/entity/<id>`
- Sizes by framing kind:
  - person, creature, archetype: 832×1216
  - place: 1216×832
  - item, faction: 1024×1024
- WebP at quality 85.
- Seed: the first 4 bytes of sha256(key) as an unsigned int, plus the remake count, mod 2³².
- Style hash: the first 16 hex digits of sha256 over `style`, `avoid` and the kind's
  framing, joined by `\n`.
- Job kind `picture`.
  - Priority: batch 10, everything else 0. Claim orders by priority, then `run_after`,
    then `created_at`.
  - If ComfyUI can't be reached: `Postpone` 10 minutes, and the picture worker stops
    claiming for 10 minutes.
- Adapter timeouts: none while our prompt waits in ComfyUI's queue. About 180 s once it is
  running; past that, cancel it and raise `ImageFailedError`.
- Protocol 1.11: new wire fields default to `""` or `False`.
- Always finish with the full `uv run pytest -q`. Commit messages end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A secret entity: it gets no picture path in views, the endpoint answers 404, nothing is
   queued, and its prompt never includes secret facts. *(Task 8 and Task 9 tests)*
2. The generator is down or the laptop is off:
   - play is unaffected
   - picture jobs postpone without using an attempt
   - the API still answers 202
   - nothing ends up permanently failed

   *(Task 6 test)*
3. Another player's game pictures: the endpoint answers 404, the same as for a game that
   doesn't exist. Admins can see them. *(Task 8 test)*
4. Pictures off (no URL):
   - no jobs are queued
   - `UserInfo.pictures` is false
   - the web client never requests a picture
   - views still build

   *(Task 8 and Task 11 tests)*
5. A batch of hundreds queued: a player's on-demand picture and a memory pass both run
   before it. "Stop" removes only that pack's queued batch jobs. *(Task 5 and Task 12
   tests)*

---

### Task 1: Review fixes

**Files:**
- `application/brain/game_master.py`
- `application/games.py`
- `application/pack_admin.py`
- `application/packs.py`
- `domain/models.py`
- `application/brain/lookups.py`
- `adapters/llm/*` (the callers of `LookupTool.run`)
- `application/trade.py`
- `entrypoints/wiring.py`
- the tests next to each

The steps are one commit each, each with a test that fails first where behaviour is
pinned:

- [ ] **Step 1: The game-open guard is used everywhere.** `GameMaster.take_turn` and
  `retell` call `closed_reason`. Its message for a fight is `IN_A_FIGHT`, but `retell`
  raises `NOT_IN_A_FIGHT`, so keep `retell`'s message: `closed_reason` gains a keyword
  `fight=` naming the message to use. Pin each path with an existing test (ended game; game
  in a fight).
- [ ] **Step 2: `OwnedGame.execute` calls `world_in`.** No new test: the existing
  `test_locked_world`/owned-game tests cover it.
- [ ] **Step 3: one `PackVersion.new(...)` factory, used by `UploadPack` and `publish`.**
  Its signature: `PackVersion.new(manifest: PackManifest, files: PackFiles, *, checksum: str,
  revision: int, published: bool, builtin: bool, now: datetime) -> PackVersion`. Test:
  `test_pack_version_new_copies_the_manifest`.
- [ ] **Step 4: `LookupTool` becomes generic.** `LookupTool[A: BaseModel]` with
  `input_model: type[A]` and `run: Callable[[A], Awaitable[str]]`. The `assert isinstance`
  lines go; the adapters validate the tool input with `input_model.model_validate` before
  calling `run`. Mypy proves it; the existing lookup tests stay green.
- [ ] **Step 5: `build_services` builds `FightService` once.** Its tactician and aftermath
  come from `FightStory` when a model is set. `_replace` in `trade.py` is deleted:
  `dataclasses.replace` is called directly with typed keywords (no `type: ignore`).
- [ ] **Step 6:** `uv run pytest -q -m "not docker and not slow"` green; commit each step.

Ruling (recorded in the ledger): the full split of `Services` into groups is deferred. It
would touch 31 files with no change in behaviour. New picture services go into one
`pictures: PictureServices` group, as the pattern to follow later.

### Task 2: The art style in the pack

**Files:**
- Create `packages/engine/src/taleweaver_engine/packs/art.py`
- Modify `packs/manifest.py`, `packs/resolve.py` (`ResolvedPack.art`) and both built-in
  `pack.yml` files
- Test: `packages/engine/tests/test_art.py`

**Interfaces:**
- Produces:
  - `FramingKind = Literal["person","creature","place","faction","item","archetype"]`
  - `ArtStyle(style: str, avoid: str, framing: Mapping[FramingKind, str])`, frozen; each
    framing must contain `{subject}`
  - `DEFAULT_ART: ArtStyle`
  - `ArtStyle.framing_for(kind) -> str`, which falls back to `DEFAULT_FRAMING[kind]`
  - `PackManifest.art: ArtStyle | None = None`
  - `ResolvedPack.art: ArtStyle`: the last in the chain that sets it, else `DEFAULT_ART`

- [ ] **Step 1: write the failing tests.**
  - `test_art_is_inherited_like_currency`: parent sets art, child doesn't → parent's; child
    sets → child's.
  - `test_missing_framing_falls_back_to_default`.
  - `test_framing_without_subject_is_rejected` (a `PackError` from parsing).
  - `test_no_art_anywhere_gives_the_default`.
  - `test_builtin_packs_have_art`, which loads both built-in packs.
- [ ] **Step 2:** run them and watch them fail.
- [ ] **Step 3: implement.** The default framings are the ones in spec Section 4. The
  default style is "painted fantasy illustration, rich colour, soft light, detailed". The
  default avoid is "text, watermark, signature, photograph, nudity, gore, blurry,
  deformed".
- [ ] **Step 4: add an `art` section to each built-in pack.**
  - Warhammer: grim oil painting, muted earth tones, heavy chiaroscuro, Old World woodcut
    feel.
  - Witcher: muted naturalistic painting, overcast Slavic landscape light, weathered
    textures.
- [ ] **Step 5:** tests pass, then `uv run pytest -q -m "not docker and not slow"`. Commit.

### Task 3: Prompts

**Files:**
- Create `packages/server/src/taleweaver_server/domain/pictures.py` (models)
- Create `application/pictures/prompt.py` (pure)
- Test: `tests/test_picture_prompt.py`

**Interfaces:**
- Produces in `domain/pictures.py`:
  - `PictureKind = Literal["creature","item","archetype","member","entity"]`, the kind
    used in keys
  - `PictureKey`, a frozen model: `scope: Literal["pack","game"]`, `owner: str` (pack id,
    or the game id as text), `kind: PictureKind`, `subject: str`
  - `PictureKey.text` is the key string; `PictureKey.parse(text) -> PictureKey` raises
    `ValueError` on bad input. Subject ids match `^[a-z0-9][a-z0-9_-]{0,63}$`.
  - `PictureRequest`: frozen; `prompt`, `negative`, `width`, `height`, `seed`,
    `style_hash`
  - `Picture`: frozen; `key: str`, `pack_id: str | None`, `game_id: UUID | None`,
    `kind: PictureKind`, `subject_id`, `prompt`, `negative`, `style_hash`, `seed`,
    `remakes: int`, `checkpoint`, `width`, `height`, `created_at`
  - `PictureData = tuple[Picture, bytes]`
- Produces in `application/pictures/prompt.py`:
  - `subject_text(name: str, details: Sequence[str]) -> str`: the name, then details
    joined by ", ", cut at a word boundary to at most 60 words
  - `build_request(art: ArtStyle, framing: FramingKind, key: PictureKey, subject: str,
    remakes: int) -> PictureRequest`
  - `seed_for(key_text: str, remakes: int) -> int`
  - `style_hash(art, framing) -> str`

- [ ] **Step 1: write the failing tests.**
  - `test_prompt_is_framing_then_style`: the framing has `{subject}` filled; the prompt is
    `"<framing>, <style>"`; the negative is `avoid`.
  - `test_seed_is_stable_and_moves_with_remakes`.
  - `test_style_hash_changes_with_style_or_framing_only`.
  - `test_sizes_follow_the_framing` (832×1216, 1216×832, 1024×1024).
  - `test_subject_text_is_capped_at_60_words`.
  - `test_key_round_trips_and_rejects_bad_text`: `../x`, an unknown kind, an empty subject.
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** pass. Commit.

### Task 4: Storing pictures

**Files:**
- Modify `domain/ports.py` (`PictureRepository`, `UnitOfWork.pictures`)
- Modify `adapters/db/tables.py`
- Create migration `0012_pictures.py`: the `pictures` table, and `jobs.priority int not
  null default 0`
- Create `adapters/db/repositories/pictures.py`
- Modify `adapters/db/unit_of_work.py`
- Modify `tests/fakes.py` (`MemoryData.pictures`, `MemoryPictures`, FLAT)
- Test: `tests/test_repository_contract.py` (runs on memory and Postgres) and
  `tests/test_migrate.py`

**Interfaces:**
- Produces, `PictureRepository`:
  - `get(key: str) -> PictureData | None`
  - `info(key: str) -> Picture | None` (without the bytes)
  - `put(picture: Picture, data: bytes) -> None` (insert or replace)
  - `for_pack(pack_id: str, kind: PictureKind | None) -> list[Picture]`
  - `for_game(game_id: UUID) -> list[Picture]`
- The table: `key` text primary key, `pack_id` text null, `game_id` uuid null (FK
  `games.id` `ON DELETE CASCADE`), check exactly one of those two is set, `kind`,
  `subject_id`, `prompt`, `negative`, `style_hash`, `seed` bigint, `remakes`, `checkpoint`,
  `width`, `height`, `data` bytea, `created_at`. Index on `pack_id`.
- The memory fake deletes a game's pictures where it deletes the game.

- [ ] **Step 1: write the failing contract tests.**
  - `test_picture_round_trip_and_replace`
  - `test_pictures_listed_by_pack_and_kind`
  - `test_game_pictures_go_with_the_game`: delete the game, and its pictures are gone
    while pack pictures stay
  - `test_picture_needs_exactly_one_owner` (Postgres: an `IntegrityError` wrapped as the
    repo's usual error, or a `ValueError` raised before insert in both)
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement. The migration downgrade drops the table and the column; that
  is acceptable, since it only holds regenerable art.
- [ ] **Step 4:** `uv run pytest -q tests/test_repository_contract.py tests/test_migrate.py`
  passes, including Postgres. Commit.

### Task 5: Priority and kinds in the job queue

**Files:**
- `domain/memory.py` (`JobKind` gains `"picture"`; `Job.priority: int = 0`)
- `domain/ports.py` (`JobRepository.enqueue(..., priority: int = 0)`;
  `claim(now, stale_before, kinds: Collection[JobKind] | None = None)`;
  `cancel_queued(kind: JobKind, key_prefix: str, min_priority: int) -> int`;
  `failed(kind: JobKind, key_prefix: str) -> list[Job]`)
- `adapters/db/repositories/memory.py`
- `tests/fakes.py`
- `application/jobs.py` (`RunNextJob(..., kinds=None)`)
- `entrypoints/worker.py` (`--kinds a,b`, validated against `JobKind`)
- Tests: `test_repository_contract.py`, `test_jobs.py`, `test_worker.py`

- [ ] **Step 1: write the failing tests.**
  - `test_claim_takes_lower_priority_first`: a batch job (10) due earlier, a normal one
    (0) due later; claim takes the normal one.
  - `test_claim_can_be_limited_to_kinds`.
  - `test_cancel_queued_removes_only_matching_queued_batch_jobs`: running ones and
    priority-0 ones stay.
  - `test_failed_lists_given_up_jobs_by_key_prefix`.
  - `test_worker_kinds_option_is_parsed_and_rejects_unknown_kinds`.
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement. Re-enqueueing a key whose last job failed is allowed (the
  uniqueness covers only unfinished jobs, as today).
- [ ] **Step 4:** pass, on both backends. Commit.

### Task 6: Making a picture (port, job, settings)

**Files:**
- `domain/ports.py`: the `ImageGenerator` protocol, plus `ImagesUnavailableError` and
  `ImageFailedError` in `domain/errors.py`
- Create `application/pictures/making.py`
- Modify `config.py`
- Modify `entrypoints/wiring.py` (`build_images(settings) -> ImageGenerator | None`, the
  `PictureServices` group, the `picture` handler in `build_worker`)
- Modify `entrypoints/worker.py`
- `tests/fakes.py`: `FakeImageGenerator`
- Tests: `tests/test_picture_making.py`, `test_config.py`

**Interfaces:**
- Produces:
  - `ImageGenerator.generate(request: PictureRequest) -> bytes` (WebP)
  - `ImageGenerator.checkpoint: str`
  - `ImageGenerator.ping() -> bool` (never raises)
  - `PictureSubjects`, in `application/pictures/subjects.py`. It builds the subject and
    style for a key. Its job:

    ```
    resolve(uow, key: PictureKey, *, game_hint: UUID | None) ->
        ResolvedSubject(framing: FramingKind, subject: str, art: ArtStyle,
                        pack_id: str | None, game_id: UUID | None) | None
    ```

    It returns `None` when the subject doesn't exist or is a secret entity.
    - **Art:** from the latest published version of the pack (for a game: its chain's
      last pack).
    - **Text:** from the game's content when `game_hint` is given or the key is game
      scoped; else from the latest published pack. Create it in this task.
  - `MakePicture.handle(job)`:
    - **Payload:** `{"key": text, "remakes": n, "game_hint": uuid|None}`.
    - **Steps:** resolves the subject, builds the request, calls the generator, and puts
      the picture.
    - **If the subject is gone:** finishes quietly, storing nothing.
    - **If `ImagesUnavailableError`:** raises `Postpone(now + 10 min)`.
  - `queue_picture(uow, key: PictureKey, *, priority: int = 0, remake: bool = False,
    game_hint: UUID | None = None, now) -> None`:
    - **Payload:** `remakes` = the stored picture's remakes + 1 when `remake`, else 0.
    - **Job:** enqueue `kind="picture"`, with `game_id` set to the key's game for game
      keys and `None` otherwise, and `key=key.text`.
  - Settings `images_url: str = ""`, `images_token: SecretStr | None = None`,
    `images_checkpoint: str = "sd_xl_base_1.0.safetensors"`. `images_url` must be http(s)
    when set; the error names the setting.
  - The worker: when a `picture` handler postpones because the images are unavailable,
    `RunNextJob` gets told through a `paused_until` hook, so `run_worker` stops claiming
    `picture` for 10 min. Simplest form: `MakePicture` sets `self.paused_until`, and the
    picture worker's runner checks it before claiming.

- [ ] **Step 1: write the failing tests.**
  - `test_make_picture_stores_webp_with_style_hash_and_seed`
  - `test_unreachable_generator_postpones_without_an_attempt` (via `RunNextJob`: attempts
    unchanged after the refund)
  - `test_generator_error_retries_then_gives_up`
  - `test_secret_entity_is_never_made`
  - `test_remake_uses_next_seed`
  - `test_pack_picture_from_a_game_uses_the_game_s_text_and_the_latest_style`
  - `test_images_url_must_be_http`
  - `test_pictures_off_builds_no_generator`
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** pass. Commit.

### Task 7: The ComfyUI adapter

**Files:**
- Create `adapters/images/__init__.py`, `adapters/images/comfyui.py` and
  `adapters/images/workflow.json` (a checkpoint loader, two CLIP text encodes, an empty
  latent, a KSampler with 25 steps, dpmpp_2m, karras, CFG 6, VAE decode, SaveImage)
- Modify `tests/confinement.py`
- Modify `packages/server/pyproject.toml` (`httpx`, `pillow`)
- Tests: `tests/test_comfyui_adapter.py` (a fake ComfyUI built with
  `httpx.MockTransport`) and `tests/test_live_comfyui.py` (`@pytest.mark.live`, skipped
  unless `TALEWEAVER_LIVE_COMFYUI=1`)

**Interfaces:**
- Produces `ComfyUI(url: str, token: str | None, checkpoint: str, *, transport:
  httpx.AsyncBaseTransport | None = None, poll_seconds: float = 1.0, run_timeout: float =
  180.0)`, implementing `ImageGenerator`.
- The flow:
  1. POST `/prompt` `{"prompt": workflow, "client_id": uuid}` → `prompt_id`.
  2. Poll GET `/history/<id>`; while it's empty, GET `/queue`. While our id is in
     `queue_pending`, wait with no limit. Once it's in `queue_running`, start the
     `run_timeout` clock.
  3. When history shows outputs, GET `/view?filename&subfolder&type` → PNG → Pillow → WebP
     q85.
  4. On timeout, POST `/queue` `{"delete":[id]}` and POST `/interrupt`, then raise
     `ImageFailedError`.
  5. A connect error, read error or 502/503/504 raises `ImagesUnavailableError`. Any other
     error status, or `node_errors`, raises `ImageFailedError`.
- `ping()` GETs `/system_stats` with a 3 s timeout.

- [ ] **Step 1: write the failing tests.**
  - `test_fills_the_workflow_and_returns_webp`: checks the posted graph has the prompt,
    negative, size, seed and checkpoint, and the bytes start with `RIFF....WEBP`.
  - `test_waits_while_queued_without_timing_out`.
  - `test_running_too_long_cancels_and_fails`.
  - `test_connection_refused_is_unavailable`.
  - `test_node_errors_fail`.
  - `test_token_is_sent_as_bearer`.
  - `test_ping`.
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement. Wire `build_images` to return `ComfyUI` when `images_url` is
  set. Add the confinement rows and the deps (`uv lock`).
- [ ] **Step 4:** pass. `uv run pytest -q tests/test_architecture.py` (in the repo root)
  passes. Commit.

### Task 8: Serving pictures

**Files:**
- Create `application/pictures/showing.py`
- Create `entrypoints/api/pictures.py`, registered in `app.py`
- Modify `taleweaver_protocol/auth.py` (`UserInfo.pictures: bool = False`) and its
  builder
- Tests: `tests/test_api_pictures.py`, `tests/test_picture_showing.py`

**Interfaces:**
- Produces:
  - `ShowPicture.execute(user: User, key: PictureKey) -> PictureData | Queued | None`.
    It checks:
    - game scope: the user owns the game, or is an admin; the game isn't archived
    - the subject resolves (Task 6 `PictureSubjects`)
    - the job: queued when the picture is missing and no job is unfinished and the last
      one didn't fail; `Queued` otherwise when a job is pending
    - `None`: forbidden, unknown, secret, failed, or pictures off
  - Routes:
    - `GET /api/v1/packs/{pack}/pictures/{kind}/{subject}`: kinds creature, item,
      archetype
    - `GET /api/v1/games/{game}/pictures/{kind}/{subject}`: kinds creature, item, member,
      entity. A creature or item that comes from the pack snapshot (not GM-generated)
      resolves to its **pack** key. A member who was a GM person resolves to the
      `entity` key.
  - The responses:
    - **200:** `image/webp`, `ETag: "<style_hash>-<remakes>"`,
      `Cache-Control: private, no-cache`, and 304 on `If-None-Match`
    - **202:** `Retry-After: 5`
    - **404:** otherwise
  - `ContentRepository.is_generated(game_id, kind, id) -> bool` (memory + Postgres +
    contract test) supports the snapshot-vs-generated resolution.

- [ ] **Step 1: write the failing tests.**
  - `test_missing_picture_is_queued_and_answers_202`
  - `test_ready_picture_is_served_with_etag_and_304`
  - `test_other_players_game_picture_is_404_admin_sees_it`
  - `test_secret_entity_picture_is_404_and_not_queued`
  - `test_snapshot_item_in_a_game_uses_the_pack_key`
  - `test_generated_creature_uses_the_game_key`
  - `test_recruited_member_uses_the_entity_picture`
  - `test_failed_picture_is_404_and_not_requeued`
  - `test_pictures_off_is_404_and_user_info_says_so`
  - `test_bad_kind_or_subject_is_404`
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** pass. Commit.

### Task 9: Queuing ahead of time

**Files:** `application/games.py` (`CreateGame`, `StartScenario`: the hero, and the party
created with the game); the world-change resolvers in `application/brain/resolve/` (a
person, place or faction added or revealed; a member recruited); `application/brain/memory.py`
(new entities from a memory pass). Tests in the existing test files of each.

- [ ] **Step 1: write the failing tests.**
  - `test_new_game_queues_the_hero_picture`.
  - `test_gm_adding_a_place_queues_its_picture`.
  - `test_secret_person_is_queued_only_when_revealed`.
  - `test_recruit_queues_nothing_new` (it uses the entity picture).
  - `test_pictures_off_queues_nothing`. Queuing goes through a `PictureQueue` collaborator
    (`None` when off), injected like `embedder`.
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement with `queue_picture(..., priority=0)` inside the same unit of
  work as the change.
- [ ] **Step 4:** pass. Commit.

### Task 10: Picture paths on the wire

**Files:**
- `taleweaver_protocol/play.py`, `games.py` and `catalog.py`
- `taleweaver_protocol/version.py` (1.11)
- the view builders: `fight_view.py`, `trade.py` (`shop_view`), `gear.py`, `levelup.py`
  (`camp_view`), the loot view, `knowledge.py` (`codex_entry`, `look`), the status line,
  the catalog (`ArchetypeInfo`) and the games list (`GameSummary`)
- Create `application/pictures/paths.py`
- `tools/gen_web_protocol.py` output (`web/src/protocol/generated.ts`)
- Tests: `tests/test_views.py` and others next to each builder

**Interfaces:**
- Produces:
  - `game_picture(game_id, kind, subject_id) -> str`, giving
    `/api/v1/games/<game>/pictures/<kind>/<id>`
  - `pack_picture(pack_id, kind, subject_id) -> str`
  - New wire fields, all `str = ""`:
    - `picture`: on `FightCombatant`, `ShopLine`, `GearLine`, `WornLine`, `LootItem`,
      `CampMember`, `Panel`, `ArchetypeInfo`
    - `StatusLine.hero_picture` and `place_picture`
    - `GameSummary.hero_picture`
  - Paths are always filled (pure views); the web client fetches only when
    `UserInfo.pictures`. *(Ruling: this keeps views pure and free of settings; it costs
    nothing on the wire.)*
  - Paths for each view:
    - **Combatants:** the party → `member`; an enemy with `creature_id` → `creature`; an
      enemy that is a GM person → `entity`.
    - **Status line:** the place picture is "" when the place is unknown or secret.
    - **Panels:** only the codex entry of a person, place or faction, and `look` at an
      item.

- [ ] **Step 1: write the failing tests** for each builder's path: one test per view,
  named `test_<view>_carries_picture_paths`, plus
  `test_secret_place_has_no_place_picture`.
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement. Bump the protocol and regenerate `generated.ts`.
- [ ] **Step 4:** pass, including the stale-generated test. Commit.

### Task 11: The web client

**Files:**
- Create `web/src/ui/Picture.tsx` (+ CSS in the ui stylesheet)
- Modify `web/src/App.tsx` (a `PicturesContext` from `user.pictures`)
- Modify `pages/Games.tsx`, `pages/NewGame.tsx`, `play/ui/SidePanel.tsx`,
  `play/ui/` panel rendering, `screens/Fight.tsx`, `Camp.tsx`, `Shop.tsx`, `Gear.tsx` and
  the loot screen
- Tests: `web/src/ui/Picture.test.tsx` and the existing screen tests

**Interfaces:**
- Produces `<Picture src={path} name={name} size={n} foe? shape="round"|"card"|"banner" />`.
  - It renders `<Sigil>` while waiting, when off, and on give-up.
  - It fetches with `credentials: "same-origin"`:
    - **On 202:** retry after `Retry-After` seconds (default 5), until 180 s have passed.
    - **On 200:** an object URL in an `<img alt="">` that fades in.
    - **On 404 or an error:** the sigil, for good.
  - It revokes object URLs on unmount.

- [ ] **Step 1: write the failing tests.**
  - `shows the sigil and never fetches when pictures are off`.
  - `swaps in the picture after a 202 then 200` (fake timers).
  - `gives up after three minutes`.
  - `a 404 keeps the sigil`.
  - In `Fight`, `Camp` and `Shop`: one test each that a picture path renders a `<Picture>`
    (role img hidden; check via the `data-picture` attribute).
- [ ] **Step 2:** watch them fail (`npm --prefix web test`).
- [ ] **Step 3: implement the placements.**
  - **Games list:** the hero.
  - **Side panel:** the party, plus a place banner above the party.
  - **Fight:** the combatants.
  - **Camp:** the members.
  - **Shop, gear, loot:** a 36 px thumbnail per row, and a card picture in the detail
    region.
  - **Codex/look panels:** a card above the rows.
  - **NewGame:** a thumbnail in the calling list, and a card in the details.
- [ ] **Step 4:** pass. Run `npm --prefix web run typecheck` and the build. Commit.

### Task 12: Admin panel

**Files:**
- Create `application/pictures/admin.py`: `PackPictures` (counts and gallery),
  `MakeMissing`, `RemakeOlder`, `RetryFailed`, `StopBatch`, `RemakePicture`,
  `GamePictures` and `ImagesStatus`
- Modify `entrypoints/admin/routes/packs.py` and `games.py`, plus the dashboard
- Templates: `pack.html` (the Pictures card), new `pack_pictures.html`, `game.html` (a grid)
  and `dashboard.html` (a status line)
- `GET /admin/pictures/<key>` serves the bytes to admins
- Tests: `tests/test_picture_admin.py`, `tests/test_admin_web.py`

**Interfaces:**
- Produces:
  - `PackPictures.execute(admin, pack_id) -> PackPicturesView(counts: dict[kind,
    KindCounts(made, missing, older, failed)], items: list[PictureRow])`. Missing is
    counted against the latest published registry: creatures, items and archetypes.
  - `MakeMissing` queues every missing picture that has no unfinished job at priority 10.
  - `RemakeOlder` queues remakes at 10.
  - `RetryFailed` re-queues failed ones at 10.
  - `StopBatch` calls `cancel_queued("picture", "pack/<id>/", 10)`.
  - `RemakePicture(admin, key)` queues a remake at priority 0.
  - Each writes an audit entry: `make_pictures`, `remake_older_pictures`,
    `retry_failed_pictures`, `stop_pictures`, `remake_picture`.

- [ ] **Step 1: write the failing tests.**
  - `test_counts_by_kind_made_missing_older_failed`
  - `test_make_missing_queues_batch_jobs_once`
  - `test_stop_removes_only_this_packs_queued_batch_jobs`
  - `test_remake_queues_next_seed_at_normal_priority`
  - `test_retry_failed_requeues`
  - `test_actions_are_audited`
  - `test_pack_page_shows_pictures_card_and_buttons_work` (admin web, CSRF)
  - `test_pictures_off_hides_the_card`
  - `test_dashboard_shows_image_service_state`
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement. Use the existing Tabler components: a card with a table of
  counts, buttons in forms with CSRF; a gallery grid of `<img loading="lazy">`, filters as
  query params `kind` and `state`.
- [ ] **Step 4:** pass. Commit.

### Task 13: Deploy, journeys and docs

**Files:**
- Create `deploy/comfyui.Dockerfile` (a CUDA runtime base; ComfyUI pinned by tag; an
  entry script that downloads `sd_xl_base_1.0.safetensors` into `/models/checkpoints` when
  it's missing, then runs `main.py --listen 0.0.0.0 --port 8188`)
- Modify `deploy/compose.yml`:
  - `comfyui` under `profiles: [images]`, with an NVIDIA device reservation and a
    `comfy-models` volume
  - `picture-worker` under `profiles: [images]`, running `taleweaver-worker --kinds
    picture` with `TALEWEAVER_IMAGES_URL: http://comfyui:8188`
  - `worker` runs `--kinds memory_pass,embed,recap`
  - `api` gets `TALEWEAVER_IMAGES_URL` too (to report pictures on and ping)
- Modify the production compose, if one exists (the same `picture-worker`; the URL from
  `.env`)
- Modify `.env.example`, `docs/deploy.md` (a "Pictures" section: on this machine, or
  remote through Tailscale), `README.md` and `CLAUDE.md` (the commands and the live test)
- Modify `tests/web_e2e_server.py` (the fake generator; pictures on) and
  `web/e2e/journeys.spec.ts` (a journey: a shop item's picture appears)
- Modify `tests/test_deploy.py` (compose has the services and profiles)
- Update `docs/parity.md` if it lists screens

- [ ] **Step 1: write the failing tests.**
  - `test_compose_has_comfyui_and_picture_worker_under_images_profile`.
  - `test_env_example_lists_image_settings`.
  - The journey: `pictures appear in the shop and the fight`. It checks an `img` inside a
    `[data-picture]` with `naturalWidth > 0`.
- [ ] **Step 2:** watch them fail.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** the full `uv run pytest -q` passes. Commit.
- [ ] **Step 5 (manual check, outside the gate):**
  - `docker compose -f deploy/compose.yml --profile images up -d --build`, then make one
    picture end to end.
  - If the download or the GPU isn't available, ledger it and report it. It is not a gate
    failure.
