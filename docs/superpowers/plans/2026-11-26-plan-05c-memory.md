# Plan 5c: Memory — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The game master remembers.
- Every few turns a **memory keeper** (the cheap model, in a background **worker**) reads
  the turns about to leave the verbatim window. It writes facts, scene summaries and new
  people and places.
- Facts and summaries are indexed for **hybrid search** (Postgres full-text plus pgvector,
  using local fastembed embeddings), and each turn's context includes the relevant ones.
- The GM can `recall` more.
- A returning player is greeted with a **"Previously:"** recap that was prepared while the
  game sat idle.

**Architecture:**
- **New tables:** `facts`, `memory_docs` (a `tsvector` column and a `vector(384)` column)
  and `jobs`. `game_state` gains a memory cursor and a recap.
- **The worker:** a second entrypoint, `taleweaver-worker`, from the same server package.
  It polls `jobs` with `FOR UPDATE SKIP LOCKED` and runs registered handlers: memory pass,
  embed and recap.
- **The keeper's lock:** it calls the model without holding the game lock, then applies its
  reply under the lock, only if the batch it read is still unread. Turns never wait for
  memory.

**Tech Stack:** pgvector, using the `pgvector` Python package 0.5.x (`pgvector.sqlalchemy.VECTOR`);
`fastembed` 0.9.x (`TextEmbedding("BAAI/bge-small-en-v1.5")`, 384-dimension float32);
Postgres full-text search with the `simple` configuration; the 5a `LLMClient` with
`claude-haiku-5-5`; SQLAlchemy Core; Alembic.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §8.2 (memory keeper, recap)
- §8.3 (context: relevant facts, recent summaries, secrets)
- §8.4 (metering, limits)
- §10 (facts, memory_docs, jobs, embeddings)
- §13 (worker, jobs)
- §17 (cadence and budgets: start from InfinityRoll)

**Not in this plan:**
- The OpenAI adapter is plan 5d.
- `/journal`, `/codex`, `/recall` and `/find` screens are milestone 6. This plan gives the GM
  a `recall` lookup only.
- Embedding story lines is milestone 6, with `/find`.
- The spec's `relations` table is milestone 6, with the codex. The keeper records
  relationships as facts until then.

## Global Constraints

- **Server layers and confinement:**
  - Server layers are `domain ← application ← adapters ← entrypoints`.
  - In `tests/confinement.py`, `pgvector` is allowed only in `taleweaver_server.adapters.db`,
    and `fastembed` only in `taleweaver_server.adapters.embeddings.fastembed`.
- **Tests:** they never download the embedding model or call a model API. They use
  `FakeEmbedder` and `ScriptedLLM`. A real-model embedder test is opt-in with
  `TALEWEAVER_LIVE_EMBED=1`, using the `live` marker.
- **Reply schemas:** they follow 5b's rule. There are no nullable fields, and the union count
  stays at 16 or fewer and the optional count at 24 or fewer per request.
  `schema_helpers.union_params` and `optional_params` pin this.
- **Secrets:**
  - A secret fact, or a fact about a secret entity, appears only in GM-only context, marked
    `[secret] `.
  - It never appears in the recap, a story block, or any player-facing text.
- **Background spend:**
  - Model calls in the worker go through `MeteredLLM`, with the game owner's user id and the
    game id.
  - A job whose owner is over their spend limit is postponed, not run.
- **Cadence (§17, from InfinityRoll):**
  - `MEMORY_WINDOW = 8`: unread turns that trigger a pass.
  - `MEMORY_BATCH = 5`: turns read per pass.
  - `IDLE_MINUTES = 20`: a game is idle and gets a recap prepared.
  - `MAX_ATTEMPTS = 3`, with retry delays `(60, 300, 1800)` seconds.
  - `STALE_MINUTES = 10`: a running job older than this is claimed again.
  - `BEHIND_AFTER = 3`: consecutive failed passes before the player is told.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **A partly bad keeper reply.** Some items are invalid: an unknown subject, superseding a
   fact that doesn't exist or belongs to another game, a taken entity id, empty text. Each
   bad item is dropped and logged, and every good item is applied. One bad fact never loses
   the batch.
2. **A turn and a pass racing.**
   - A turn commits while a pass is calling the model. The pass applies only if
     `memory_next` is unchanged; otherwise it does nothing and is not an error.
   - A second pass for the same batch is a no-op.
   - No turn ever waits for the model.
3. **The worker crashes mid-job.** The job is claimed again after `STALE_MINUTES`. Running it
   twice changes nothing twice: pass and recap are guarded by the cursor, and embed only
   fills empty vectors.
4. **Secrets in the recap.** The recap's input excludes secret facts and summaries flagged
   secret. Its prompt forbids `[secret]` content. A test asserts a secret fact's text never
   reaches the recap prompt.
5. **No embedder, or no worker.** With `embedder=none`, or before vectors exist, search
   uses full-text only and turns work exactly as in 5b. With no worker running, jobs wait
   and nothing breaks. No recap means no "Previously:".

---

## File Structure

| File | Responsibility |
|---|---|
| `server/domain/memory.py` (new) | `Fact`, `MemoryDoc`, `DocKind`, `EMBED_DIM = 384`, `Job`, `JobKind`, `JobStatus` |
| `server/domain/models.py` | `GameState` gains `memory_next`, `memory_failures`, `recap`, `recap_turn`, `recap_shown_turn` |
| `server/domain/ports.py` | `MemoryRepository`, `JobRepository`, `Embedder`; `UnitOfWork.memory` / `.jobs` |
| `server/adapters/db/tables.py`, `migrations/versions/0007_memory.py`, `repositories.py`, `unit_of_work.py`, `migrations/env.py` | storage, hybrid search, the job queue, migrations serialized by an advisory lock |
| `server/adapters/embeddings/__init__.py`, `fastembed.py` (new) | `FastEmbedder` |
| `server/application/jobs.py` (new) | `RunNextJob`, handler registry, backoff |
| `server/application/brain/memory.py` (new) | `MemoryReply`, `MemoryPass`, `EmbedDocs` |
| `server/application/brain/recap.py` (new) | `RecapReply`, `PrepareRecap`, `ShowRecap` |
| `server/application/brain/context.py`, `lookups.py`, `game_master.py`, `prompts.py`, `roles.py` | memory sections, `recall`, enqueueing, the "memory is behind" notice, `MEMORY` / `RECAP` roles |
| `server/entrypoints/worker.py` (new), `wiring.py`, `api/play.py`, `serve.py`, `config.py` | the worker, wiring, the recap on connect, embedder settings |
| `server/pyproject.toml` | `pgvector>=0.5`, `fastembed>=0.9`; script `taleweaver-worker` |
| `deploy/compose.yml` | a `worker` service and a model-cache volume |
| tests | `memory_fakes` in `fakes.py` (`FakeEmbedder`), contract tests, `test_jobs.py`, `test_memory_pass.py`, `test_recap.py`, `test_context.py`, `test_play_ws.py`, `test_worker.py`, `test_live_embed.py` |

---

### Task 1: Memory storage and hybrid search

**Files:**
- Create: `packages/server/src/taleweaver_server/domain/memory.py`
- Modify: `domain/models.py` (`GameState`), `domain/ports.py`
- Modify: `adapters/db/tables.py`, `repositories.py` (`SqlMemory`, the `_state_values`
  columns) and `unit_of_work.py`
- Create: `adapters/db/migrations/versions/0007_memory.py`
- Modify: `packages/server/pyproject.toml` (`pgvector>=0.5`), `tests/confinement.py`
  (a `pgvector` row)
- Modify: `packages/server/tests/fakes.py` (`MemoryMemory`), `db_helpers.py`,
  `test_schema.py`
- Test: `packages/server/tests/test_repository_contract.py`

**Interfaces:**
- Produces, in `domain/memory.py`:
  - `EMBED_DIM = 384`
  - `DocKind = Literal["fact", "summary"]`
  - `class Fact` (frozen):
    - `id: UUID`, `game_id: UUID`
    - `subject_id: str | None`: an entity id
    - `text: str`, `secret: bool`
    - `created_turn: int`
    - `superseded_by: UUID | None = None`
  - `class MemoryDoc` (frozen), the search index:
    - `id: UUID`, `game_id: UUID`, `kind: DocKind`
    - `fact_id: UUID | None`
    - `text: str`, `secret: bool`
    - `turn_from: int`, `turn_to: int`
    - `created_at: datetime`
- `GameState` gains:
  - `memory_next: int = 1`: the first turn not yet read by a pass
  - `memory_failures: int = 0`
  - `recap: str = ""`
  - `recap_turn: int = -1`
  - `recap_shown_turn: int = -1`
- `MemoryRepository`:
  - `add_fact(fact) -> None`: also adds its `fact` doc.
  - `supersede(game_id, fact_id, by: Fact | None) -> bool`: sets `superseded_by` (or only
    retires the fact when `by` is `None`), deletes its doc, and adds `by`. Returns `False`
    when the fact isn't in that game or is already superseded.
  - `facts(game_id, *, subjects: Collection[str] | None = None) -> list[Fact]`: current
    (not superseded) facts, oldest first.
  - `add_summary(doc) -> None`
  - `summaries(game_id, limit) -> list[MemoryDoc]`: the newest `limit`, oldest first.
  - `unembedded(limit) -> list[MemoryDoc]`: docs whose embedding is null, across games.
  - `set_embedding(doc_id, vector: Sequence[float]) -> None`
  - `search(game_id, text: str, vector: Sequence[float] | None, *, limit: int, secrets: bool) -> list[MemoryDoc]`
- Tables (migration `0007_memory`; its downgrade refuses while `facts` or `memory_docs`
  hold rows):
  - `facts`:
    - Primary key `id`. `game_id` has a foreign key with cascade and an index.
    - `subject_id` is nullable text. `text` is text. `secret` is a boolean.
    - `created_turn` is an integer. `superseded_by` is a nullable UUID.
  - `memory_docs`:
    - Primary key `id`. `game_id` has a foreign key with cascade.
    - `kind` text, `fact_id` nullable UUID, `text`, `secret` boolean, `turn_from` and
      `turn_to` integers, `created_at`.
    - `tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED`, declared as
      `Computed` in `tables.py`.
    - `embedding vector(384)` nullable.
    - Indexes:
      - `ix_memory_docs_game` on `(game_id, kind)`
      - GIN `ix_memory_docs_tsv` on `tsv`
      - HNSW `ix_memory_docs_embedding` on `embedding vector_cosine_ops`
  - `game_state` gains the five memory columns, with server defaults.
- `search` algorithm (SQL):
  1. **Full-text rank.** `query = to_tsquery('simple', ' | '.join(words))`, where `words` are
     the lowercased `[a-z0-9]+` tokens of `text` of at least 3 characters, at most 16, with
     duplicates dropped. With no words, there are no full-text hits. Rank by
     `ts_rank(tsv, query)`, top 20.
  2. **Vector rank.** When `vector` is given, order by
     `embedding.cosine_distance(vector)` over non-null embeddings, top 20.
  3. **Merge** with reciprocal rank fusion, `score = Σ 1/(60 + rank)`, and return the top
     `limit`.

  Every query filters `game_id`, and `NOT secret` unless `secrets`.

  The memory fake scores by word overlap, plus cosine when both vectors exist, with the same
  fusion.

- [ ] **Step 1: Write the failing contract tests.** They run on memory and SQL:
  - `test_facts_add_list_by_subject_and_supersede`:
    - Facts about `haske` and `wendt`. `facts(subjects={"haske"})` returns one.
    - `supersede` with a corrected fact replaces it: the old one is gone from `facts`, and
      the new one is listed.
    - Superseding it again returns `False`, and so does a fact id from another game.
  - `test_summaries_newest_last`: three summaries, `summaries(limit=2)` returns the two
    newest, oldest first.
  - `test_search_full_text_secrets_and_games`:
    - Docs "Haske owes the guild money", "The marsh road floods at night", and a secret
      "Haske sank the wagons".
    - `search(text="who is haske", vector=None, limit=5, secrets=False)` returns only the
      first.
    - With `secrets=True`, both Haske docs come back.
    - Another game's doc never appears.
  - `test_search_fuses_vectors_when_present`:
    - Embeddings set with `FakeEmbedder`. A query whose words match nothing but whose vector
      equals one doc's returns that doc first.
  - `test_unembedded_and_set_embedding`: two docs start unembedded; after `set_embedding`,
    one remains.
  - `test_state_round_trips_memory_fields`: `memory_next=6`, `recap="Previously…"` and
    `recap_turn=5` survive `save_state` and `get_state`.
  - In `test_schema.py`:
    - The table set includes `facts`, `memory_docs` and `jobs` (jobs arrives in Task 2;
      add it then).
    - `test_metadata_matches_migrations` stays green. If Alembic can't compare the generated
      column or the HNSW index's operator class, filter exactly that object in the test's
      comparison, with a comment.

  `FakeEmbedder` (in `fakes.py`) gives deterministic unit vectors of `EMBED_DIM` from a hash
  of the lowercased words. Equal texts give equal vectors, and texts that share words are
  closer.

- [ ] **Step 2: Run them.**
  `uv run pytest -q packages/server/tests/test_repository_contract.py -k "facts or summaries or search or embed or memory_fields"`
  → FAIL (`AttributeError: … 'memory'`).

- [ ] **Step 3: Implement.**
  - Use `pgvector.sqlalchemy.VECTOR(EMBED_DIM)` in `tables.py`.
  - The SQL contract test proves that vectors round-trip through the asyncpg dialect. If they
    don't, register the codec on connect:
    `event.listens_for(engine.sync_engine, "connect")`, then
    `dbapi_connection.run_async(pgvector.asyncpg.register_vector)` in `create_db_engine`.
  - Ledger which one was needed.

- [ ] **Step 4: Run the whole gate:** `uv run pytest -q` → PASS, including Docker.

- [ ] **Step 5: Commit**
  `git commit -m "feat(memory): facts, summaries and hybrid search with migration 0007"`

---

### Task 2: The job queue and the worker

**Files:**
- Modify: `domain/memory.py` (`Job`, `JobKind`, `JobStatus`), `domain/ports.py`
  (`JobRepository`, `UnitOfWork.jobs`)
- Modify: `adapters/db/tables.py`, `repositories.py` (`SqlJobs`), migration `0007_memory`
  (`jobs`, in the same revision because nothing has shipped)
- Modify: `adapters/db/migrations/env.py`: run migrations under
  `pg_advisory_xact_lock(hashtextextended('taleweaver:migrate', 0))`, so the API and worker
  starting together don't race.
- Create: `packages/server/src/taleweaver_server/application/jobs.py`
- Create: `packages/server/src/taleweaver_server/entrypoints/worker.py`, with the
  `taleweaver-worker` script in `pyproject.toml`
- Modify: `deploy/compose.yml` (a `worker` service, same image, command
  `taleweaver-worker`)
- Test: `packages/server/tests/test_repository_contract.py`, `test_jobs.py`,
  `test_schema.py` (concurrent migrations), `test_worker.py`

**Interfaces:**
- `JobKind = Literal["memory_pass", "embed", "recap"]`;
  `JobStatus = Literal["queued", "running", "done", "failed"]`.
- `class Job` (frozen):
  - `id: UUID`, `kind: JobKind`
  - `game_id: UUID | None`: embed jobs are global
  - `key: str`, `payload: dict[str, Any]`
  - `status: JobStatus`, `attempts: int`
  - `run_after: datetime`, `last_error: str | None`
  - `created_at: datetime`, `updated_at: datetime`
- The `jobs` table:
  - Those columns, with an index on `(status, run_after)`.
  - A partial unique index `ux_jobs_pending` on `(kind, coalesce(game_id::text, ''), key)`
    `WHERE status IN ('queued', 'running')`.
- `JobRepository`:
  - `enqueue(kind, game_id, key, payload, run_after, *, reschedule=False) -> None`. When an
    unfinished job with the same `(kind, game_id, key)` exists, nothing new is added. With
    `reschedule`, a queued one gets the new `run_after`.
  - `claim(now, stale_before) -> Job | None`. It takes the oldest job that is either queued
    with `run_after <= now`, or running with `updated_at < stale_before`. It marks it
    `running`, increments `attempts` and sets `updated_at = now`. SQL uses
    `FOR UPDATE SKIP LOCKED`.
  - `finish(id, now)`, `retry(id, run_after, error, now, *, refund=False)` (with `refund`,
    the claim's attempt is given back), and `give_up(id, error, now)`.
  - `error` is cut to 200 characters. It holds the exception type and the domain message,
    never secrets.
- In `application/jobs.py`:
  - `Handler = Callable[[Job], Awaitable[None]]`
  - `class Postpone(Exception)`, with `until: datetime`. A handler raises it to run later
    without using an attempt: spend limit, game busy, not idle yet.
  - `class RunNextJob(uow_factory, handlers: Mapping[JobKind, Handler], clock)`, with
    `execute() -> bool` (`False` when there was nothing to do). It claims, then dispatches:
    - success → `finish`
    - `Postpone` → `retry(..., refund=True)` at `until`
    - any other exception → `retry` after `RETRY_DELAYS[attempts - 1]` seconds while
      `attempts < MAX_ATTEMPTS`, else `give_up`. It is logged with `log.exception`.
  - An unknown kind is `give_up("no handler")`.
- `entrypoints/worker.py`:
  - `main()` loads settings, runs `migrate`, builds services (the same `build_services`) and
    the handlers, then loops:
    `while not stopping: if not await run_next.execute(): await asyncio.sleep(POLL_SECONDS)`,
    with `POLL_SECONDS = 2`.
  - SIGTERM and SIGINT set `stopping`, and the current job finishes first.

- [ ] **Step 1: Write the failing tests.**
  - Contract `test_jobs_enqueue_dedupes_claims_and_reschedules`:
    - Enqueueing the same pending key twice gives one job. With `reschedule`, its
      `run_after` moves.
    - `claim` before `run_after` returns `None`. At `run_after` it returns the job, running
      with attempts 1.
    - A second claim returns `None` while the job is fresh, and returns it again once
      `stale_before` is past `updated_at`.
    - After `finish`, enqueueing the same key creates a new job.
  - SQL-only `test_claim_skips_locked_rows`: two claimers in separate units of work get
    different jobs.
  - In `test_jobs.py`, using memory storage and a `FakeClock`:
    - `test_success_finishes`
    - `test_failure_retries_with_backoff_then_gives_up`: `run_after` advances 60 s, then
      300 s, and the third failure leaves status `failed`
    - `test_postpone_does_not_use_an_attempt`
    - `test_unknown_kind_gives_up`
    - `test_nothing_to_do_returns_false`
  - In `test_schema.py`:
    - `test_two_concurrent_migrations_both_succeed`, on a fresh throwaway database as in
      5b's downgrade test: two threads run `migrate` and both return.
  - In `test_worker.py`:
    - `test_worker_stops_after_the_current_job`, with a stop event, a stub handler and memory
      storage, via `run_worker(run_next, stopping)`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Add `asyncio`, `signal` and the `worker` compose service. The
  worker needs `TALEWEAVER_DATABASE_URL` like `api`, and a named volume for the model
  cache (Task 3's `embed_cache_dir`).

- [ ] **Step 4: Run the whole gate.** Expected: PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(jobs): a Postgres job queue and the worker entrypoint"`

---

### Task 3: Embeddings

**Files:**
- Modify: `domain/ports.py`, adding `Embedder` (a Protocol):
  `async embed(texts: Sequence[str]) -> list[list[float]]`
- Create: `packages/server/src/taleweaver_server/adapters/embeddings/__init__.py` and
  `fastembed.py`
- Modify: `config.py`:
  - `embedder: Literal["fastembed", "none"] = "fastembed"`
  - `embed_cache_dir: str = ""`; empty means the library's default
- Modify: `pyproject.toml` (`fastembed>=0.9`), `tests/confinement.py` (a `fastembed` row),
  `.env.example`
- Create, in `application/brain/memory.py`: `EmbedDocs(uow_factory, embedder)`, the `embed`
  job handler
- Modify: `entrypoints/wiring.py`:
  - `build_embedder(settings) -> Embedder | None`
  - `Services.embedder`
- Test: `packages/server/tests/test_memory_pass.py` (the embed part), `test_wiring.py`,
  `test_live_embed.py`

**Interfaces:**
- `FastEmbedder(model_name="BAAI/bge-small-en-v1.5", cache_dir: str | None = None)`:
  - It builds `fastembed.TextEmbedding` lazily on first use, in `asyncio.to_thread`.
  - `embed` runs `list(model.embed(texts))` in a thread and returns plain float lists of
    length `EMBED_DIM`.
  - A lock ensures one model load. Calls are serialized with an `asyncio.Lock`, because the
    ONNX session's thread safety is not documented.
- `EmbedDocs.execute(batch=64) -> int`: embeds up to `batch` `unembedded` docs, writes them
  and commits. It returns the count. As the `embed` handler, it re-enqueues itself with
  `run_after=now` while a full batch was found.
- `build_embedder`:
  - `None` when `settings.embedder == "none"`.
  - Otherwise `FastEmbedder(cache_dir=settings.embed_cache_dir or None)`.
  - Nothing loads until first use, so the API pays the model load only when a turn first
    searches.

- [ ] **Step 1: Write the failing tests.**
  - `test_embed_docs_fills_missing_vectors_and_requeues`: three docs and `batch=2`. Two get
    `FakeEmbedder` vectors, and an `embed` job is queued for the rest. Running it again
    finishes them, and no job is left queued.
  - `test_build_embedder_none_and_fastembed`:
    - `embedder="none"` gives `None`.
    - The default gives a `FastEmbedder`, and constructing it downloads nothing (assert the
      model attribute is still unset).
  - `test_live_embed.py`, marked `live` and skipped unless `TALEWEAVER_LIVE_EMBED=1`:
    `await FastEmbedder().embed(["rain on the river"])` returns one vector of 384 floats.
    "rain on the river" is closer to "the river in the rain" than to "a guild debt".

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS. Run the live embed test once if network access
  is allowed. It downloads about 70–130 MB; record the size and the result in the ledger.

- [ ] **Step 5: Commit**
  `git commit -m "feat(memory): local embeddings with fastembed and the embed job"`

---

### Task 4: The memory keeper

**Files:**
- Modify: `application/brain/memory.py`, adding `MemoryReply` and `MemoryPass`
- Modify: `application/brain/roles.py`, adding
  `MEMORY = Role("memory", "cheap", "low", 8_000)`
- Modify: `application/brain/prompts.py`, adding `memory_instructions()`
- Modify: `application/brain/game_master.py`. At Record, it enqueues `memory_pass` (key
  `"pass"`) when `state.turn - memory_next + 1 >= MEMORY_WINDOW`. After delivering a turn,
  it sends `Notice(text=BEHIND_TEXT)` when `memory_failures >= BEHIND_AFTER`.
  `BEHIND_TEXT = "The game master's memory is falling behind — older events may be forgotten for now."`
- Modify: `entrypoints/wiring.py`, building the job handlers: `memory_pass`, `embed`
  (Task 3) and `recap` (Task 6)
- Test: `packages/server/tests/test_memory_pass.py`, `test_game_master.py`

**Interfaces:**
- `MemoryReply`, a strict reply with no nullable fields:
  - `facts: list[NewFact]`, where `NewFact` is `subject: str` (an entity id, or `""`),
    `text: str` and `secret: bool`.
  - `superseded: list[Superseded]`, where `Superseded` is `fact_id: str` and `text: str`
    (the corrected fact, or `""` to just retire it).
  - `entities: list[NewEntity]`, where `NewEntity` is `id`,
    `kind: Literal["person", "place", "faction", "thread"]`, `name`, `summary` and
    `secret: bool`.
  - `notes: list[EntityNote]`, where `EntityNote` is `id` and `summary`, and replaces that
    entity's summary.
  - `scene_summary: str`
  - Test: `union_params == 0` and `optional_params == 0`.
- `MemoryPass(uow_factory, llm_for, check_spend, models, clock)` with
  `execute(game_id) -> bool` (whether it applied anything). It is also the `memory_pass`
  handler.
  1. **Read** without the lock:
     - the game and its state
     - `first = state.memory_next` and `last = min(state.turn - (MEMORY_WINDOW - MEMORY_BATCH), first + MEMORY_BATCH - 1)`
     - if `last < first`, return `False`
     - otherwise read those turn records, the entities, and the current facts about the
       entities those turns touched
  2. **Spend:** `check_spend.execute(owner)`. A `SpendLimitError` raises
     `Postpone(until=next UTC midnight)`.
  3. **Ask:** call `structured(MEMORY.call(models), prompt, MemoryReply)`. The prompt gives
     the turns' inputs, results summaries and narration, the known ids, and the facts with
     their ids.
  4. **Apply:** in a unit of work with `lock_game`, re-read the state. If `memory_next`
     changed, return `False`. Otherwise apply each item on its own, with logged drops:
     - a fact's subject must be a known entity id, or `""`
     - a superseded fact must exist in this game
     - new entity ids must match `ENTITY_ID` and be free; secret is as given
     - a note needs a known entity
     - text must be non-empty and at most 500 characters

     A fact about a secret entity is stored as secret. Add the scene summary as a `summary`
     doc covering `first..last`. Its `secret` is `False`; the keeper is told to keep secrets
     out of it. Set `memory_next = last + 1` and `memory_failures = 0`. Enqueue `embed`,
     then commit.
  5. **On a model error** (`LLMError`): increment `memory_failures` in its own small unit of
     work under the lock, then re-raise so the job retries.

- [ ] **Step 1: Write the failing tests.** These use `memory_app`-style storage with 9 played
  turns (built with `GameMaster` and `ScriptedLLM`, or seeded directly with `TurnRecord`s)
  and `ScriptedLLM` for the keeper.
  - `test_pass_reads_the_oldest_batch_and_moves_the_cursor`:
    - With 9 turns and `memory_next=1`, the prompt contains turns 1–5 and not turn 6.
    - Afterwards `memory_next == 6`, and the facts, summary doc and new entity are stored.
    - An `embed` job is queued.
  - `test_bad_items_are_dropped_one_by_one`: a reply with an unknown subject, a foreign
    fact id, a taken entity id, an empty fact and two good facts. The two good facts are
    stored and the cursor still moves.
  - `test_fact_about_a_secret_entity_is_secret`
  - `test_a_turn_that_moved_the_cursor_meanwhile_makes_the_pass_a_no_op`. Simulate this by
    having the `ScriptedLLM` reply callback bump `memory_next` in another unit of work, or
    by running the pass twice with the same scripted reply. The second run returns `False`
    and stores nothing.
  - `test_not_enough_turns_does_nothing_and_calls_no_model`
  - `test_model_failure_counts_and_retries`: an `LLMUnavailableError` gives
    `memory_failures == 1`, and the error propagates.
  - `test_over_the_spend_limit_postpones`
  - `test_memory_reply_schema_fits_the_limits`
  - In `test_game_master.py`:
    - `test_turn_enqueues_a_pass_when_the_window_is_full`: after the 8th unread turn, one
      `memory_pass` job is queued, and further turns don't add another.
    - `test_notice_when_memory_is_behind`: with `memory_failures=3`, the turn's messages end
      with `TurnDone`, then the `Notice`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** The prompt text is the implementer's (§17). It must say to keep
  `[secret]` matters out of the scene summary.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(memory): the memory keeper writes facts, entities and scene summaries"`

---

### Task 5: Memory in the context, and `recall`

**Files:**
- Modify: `application/brain/context.py`:
  - `Budgets` gains `facts=800` and `summaries=600`.
  - `world(state, recent, memory: Remembered = Remembered())` adds two sections before
    "Recent turns": **Story so far** (summaries, oldest first) and **Relevant facts**.
- Modify: `application/brain/game_master.py`. Before Decide, it builds `Remembered`:
  - `summaries(game_id, 3)`
  - facts about entities present (the current place, the people there, the party's
    companions)
  - plus `search(text=<action> + " " + <place name>, vector=<embedder(query)> or None, limit=8, secrets=True)`

  The vector is used only when an embedder is configured, and an embedder failure falls back
  to `None` with a warning. `GameMaster` gains `embedder: Embedder | None = None`.
- Modify: `application/brain/lookups.py`. `lookup_tools(state, memory_search=None)` adds
  `recall` when a search is given (5b's callers are unchanged),
  with input `Recall{query: str}`. It returns up to 8 hits as lines, secrets marked
  `[secret] `. With nothing found it returns `"nothing remembered"`.
- Test: `packages/server/tests/test_context.py`, `test_game_master.py`, `test_plan.py` (the
  limits test now includes `Recall`)

**Interfaces:**
- `@dataclass(frozen=True) class Remembered`: `summaries: tuple[str, ...] = ()` and
  `facts: tuple[tuple[str, bool], ...] = ()` (text, secret).
- `MemorySearch = Callable[[str], Awaitable[list[MemoryDoc]]]` is built per turn by
  `GameMaster` over its unit of work.

- [ ] **Step 1: Write the failing tests.**
  - `test_world_has_story_so_far_and_relevant_facts`: secret facts are prefixed
    `[secret] `, and the sections are cut at their budgets.
  - `test_turn_context_includes_facts_found_by_search`:
    - Stored facts "Haske owes the guild money" and "The bridge is out".
    - The action "I ask Haske about the guild" puts the first in the decide prompt's
      Relevant facts.
  - `test_embedder_failure_falls_back_to_full_text`: an embedder that raises still gives
    full-text results, and the turn completes.
  - `test_recall_lookup`: `recall("guild")` returns the fact line, and `recall("zzz")`
    returns `"nothing remembered"`.
  - The limits test stays at 16 unions or fewer with the three tools.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(memory): relevant facts and the story so far in every turn, and recall"`

---

### Task 6: The recap

**Files:**
- Create: `packages/server/src/taleweaver_server/application/brain/recap.py`
- Modify: `roles.py`, adding `RECAP = Role("recap", "cheap", "low", 2_000)`, and
  `prompts.py`, adding `recap_instructions(options)`
- Modify: `game_master.py`. At Record, it enqueues `recap` (key `"recap"`,
  `run_after = now + IDLE_MINUTES`, `reschedule=True`).
- Modify: `entrypoints/api/play.py`. After the backlog and before the opening, the handler
  calls `show_recap(game_id, owner_id, sink)` under `_gm`.
- Modify: `wiring.py`, adding `Services.show_recap: ShowRecap | None`, plus the `recap`
  handler
- Test: `packages/server/tests/test_recap.py`, `test_play_ws.py`

**Interfaces:**
- `RecapReply`: `text: str`. It is strict, and the prompt asks for at most about 120 words,
  in `options.narration_language`, opening with no heading.
- `PrepareRecap(uow_factory, llm_for, check_spend, models, clock)` with
  `execute(game_id) -> bool`, also the `recap` handler:
  1. Read the state.
  2. If `now < game.last_played_at + IDLE_MINUTES`, raise `Postpone(until=last_played_at + IDLE)`.
  3. If `state.turn < 1` or `state.recap_turn == state.turn`, return `False`.
  4. Check spend: over the limit raises `Postpone` (next UTC midnight).
  5. Ask with only non-secret material: the last 3 summary docs (all `secret=False`), the
     non-secret facts about the current place and companions, and the last 2 turns' narration.
  6. Under the lock, if `state.turn` is unchanged, set `recap` and `recap_turn = state.turn`.
- `ShowRecap(uow_factory, clock)` with `execute(game_id, owner_id, sink) -> bool`. Under the
  lock, when `recap` is set and `recap_turn == state.turn > recap_shown_turn`:
  - append a system block `"Previously: {recap}"` at turn `state.turn`
  - set `recap_shown_turn = state.turn`, then commit
  - send the stored block

  A recap is shown once per turn reached. A player who returns before any new turn doesn't
  see it twice.

- [ ] **Step 1: Write the failing tests.**
  - `test_prepare_waits_until_idle` raises `Postpone`.
  - `test_prepare_writes_the_recap_from_non_secret_material`:
    - A secret fact's text and a secret entity's name are absent from the recap prompt.
    - `recap_turn == state.turn`.
  - `test_prepare_skips_when_already_current_or_no_turns` calls no model.
  - `test_show_once`:
    - The first connect gets the "Previously:" block, and the second doesn't.
    - After a new turn and a new recap, it's shown again.
  - In `test_play_ws.py`, `test_connect_shows_previously_after_the_backlog`: a recap is
    prepared, and on connect the messages are `Welcome`, the backlog blocks, then the system
    block starting `"Previously: "`.
  - In `test_game_master.py`, `test_each_turn_pushes_the_recap_back`: two turns leave one
    queued `recap` job, whose `run_after` is the later turn's time plus 20 minutes.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(memory): a 'Previously:' recap prepared while the game is idle"`

---

## Settled here (builder's calls, §17)

- **Facts and the search index:**
  - Facts live in `facts`, the relational truth with subject, secret and superseded fields.
  - `memory_docs` is the search index for facts and scene summaries.
  - Superseding deletes the old fact's doc.
- **Search:**
  - It uses the `simple` text configuration, because narration language is a game option.
  - Words are OR'd, so any shared word counts. Ranks are fused with RRF (k=60).
- **Who embeds what:**
  - The worker embeds documents.
  - The API embeds only the short query, at turn time, with the same `Embedder`, loaded on
    first use.
  - With `embedder=none`, everything is full-text.
- **The keeper doesn't create threads or quests as quests.** Decide owns those (5b). The
  keeper may add a `thread` entity for a lead the narration raised that no plan created.
- **The recap is shown once per turn reached,** stored as a system block, so a reconnect
  replays it as part of the story.
- **"Memory is behind"** is a `Notice` after the turn while `memory_failures >= 3`. A
  successful pass resets it.
