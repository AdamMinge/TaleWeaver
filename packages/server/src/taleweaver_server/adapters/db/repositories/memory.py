"""SQL repositories: Facts, memory documents and the job queue."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, exists, func, insert, not_, or_, select, text, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.orm import aliased

from taleweaver_server.domain.memory import (
    SEARCH_DEPTH,
    Fact,
    Job,
    JobKind,
    JobStatus,
    MemoryDoc,
    fuse_ranks,
    search_words,
)
from taleweaver_server.domain.models import (
    JobCounts,
)

from ..tables import (
    facts,
    jobs,
    memory_docs,
)

_DOC_COLUMNS = [c for c in memory_docs.c if c.name not in ("tsv", "embedding")]


def _fact_doc(fact: Fact) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "game_id": fact.game_id,
        "kind": "fact",
        "fact_id": fact.id,
        "text": fact.text,
        "secret": fact.secret,
        "turn_from": fact.created_turn,
        "turn_to": fact.created_turn,
        "created_at": func.now(),
    }


class SqlMemory:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add_fact(self, fact: Fact) -> None:
        await self.conn.execute(insert(facts).values(fact.model_dump()))
        await self.conn.execute(insert(memory_docs).values(_fact_doc(fact)))

    async def supersede(self, game_id: UUID, fact_id: UUID, by: Fact | None) -> bool:
        current = select(facts.c.id).where(
            facts.c.id == fact_id, facts.c.game_id == game_id, facts.c.superseded_by.is_(None)
        )
        if (await self.conn.execute(current)).first() is None:
            return False
        if by is not None:
            await self.add_fact(by)
        retired_by = by.id if by is not None else fact_id  # its own id: retired, not replaced
        await self.conn.execute(
            update(facts).where(facts.c.id == fact_id).values(superseded_by=retired_by)
        )
        await self.conn.execute(delete(memory_docs).where(memory_docs.c.fact_id == fact_id))
        return True

    async def facts(self, game_id: UUID, *, subjects: Collection[str] | None = None) -> list[Fact]:
        query = select(facts).where(facts.c.game_id == game_id, facts.c.superseded_by.is_(None))
        if subjects is not None:
            query = query.where(facts.c.subject_id.in_(list(subjects)))
        query = query.order_by(facts.c.created_turn, facts.c.id)
        return [Fact.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def add_summary(self, doc: MemoryDoc) -> None:
        await self.conn.execute(insert(memory_docs).values(doc.model_dump()))

    async def summaries(self, game_id: UUID, limit: int) -> list[MemoryDoc]:
        query = (
            select(*_DOC_COLUMNS)
            .where(memory_docs.c.game_id == game_id, memory_docs.c.kind == "summary")
            .order_by(memory_docs.c.turn_to.desc(), memory_docs.c.created_at.desc())
            .limit(limit)
        )
        rows = (await self.conn.execute(query)).all()
        return [MemoryDoc.model_validate(r._asdict()) for r in reversed(rows)]

    async def all_docs(self, game_id: UUID) -> list[MemoryDoc]:
        query = (
            select(*_DOC_COLUMNS)
            .where(memory_docs.c.game_id == game_id)
            .order_by(memory_docs.c.turn_to, memory_docs.c.created_at, memory_docs.c.id)
        )
        return [MemoryDoc.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def unembedded(self, limit: int) -> list[MemoryDoc]:
        query = (
            select(*_DOC_COLUMNS)
            .where(memory_docs.c.embedding.is_(None))
            .order_by(memory_docs.c.created_at, memory_docs.c.id)
            .limit(limit)
        )
        return [MemoryDoc.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def set_embedding(self, doc_id: UUID, vector: Sequence[float]) -> None:
        await self.conn.execute(
            update(memory_docs).where(memory_docs.c.id == doc_id).values(embedding=list(vector))
        )

    async def search(
        self,
        game_id: UUID,
        text: str,
        vector: Sequence[float] | None,
        *,
        limit: int,
        secrets: bool,
    ) -> list[MemoryDoc]:
        scope = [memory_docs.c.game_id == game_id]
        if not secrets:
            scope.append(not_(memory_docs.c.secret))
        rankings: list[list[UUID]] = []
        words = search_words(text)
        if words:
            query = func.to_tsquery("simple", " | ".join(words))
            by_text = (
                select(memory_docs.c.id)
                .where(*scope, memory_docs.c.tsv.op("@@")(query))
                .order_by(func.ts_rank(memory_docs.c.tsv, query).desc(), memory_docs.c.id)
                .limit(SEARCH_DEPTH)
            )
            rankings.append([r[0] for r in await self.conn.execute(by_text)])
        if vector is not None:
            by_meaning = (
                select(memory_docs.c.id)
                .where(*scope, memory_docs.c.embedding.is_not(None))
                .order_by(memory_docs.c.embedding.cosine_distance(list(vector)))
                .limit(SEARCH_DEPTH)
            )
            rankings.append([r[0] for r in await self.conn.execute(by_meaning)])
        ids = fuse_ranks(rankings, limit)
        if not ids:
            return []
        rows = await self.conn.execute(select(*_DOC_COLUMNS).where(memory_docs.c.id.in_(ids)))
        found = {r.id: MemoryDoc.model_validate(r._asdict()) for r in rows}
        return [found[id] for id in ids if id in found]


MAX_ERROR = 200
_PENDING = ("queued", "running")
# ux_jobs_pending's own condition, as literal SQL: Postgres proves the conflict target
# matches the partial index while planning, and a prepared statement planned generically
# (after five runs on one connection) can't see bound values, so the proof failed.
_PENDING_SQL = text("status in (" + ", ".join(f"'{s}'" for s in _PENDING) + ")")


class SqlJobs:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def enqueue(  # noqa: PLR0913 - a job's whole identity and schedule
        self,
        kind: JobKind,
        game_id: UUID | None,
        key: str,
        payload: Mapping[str, Any],
        run_after: datetime,
        *,
        reschedule: bool = False,
        priority: int = 0,
    ) -> None:
        now = func.now()
        values = {
            "id": uuid4(),
            "kind": kind,
            "game_id": game_id,
            "key": key,
            "payload": dict(payload),
            "status": "queued",
            "attempts": 0,
            "run_after": run_after,
            "last_error": None,
            "created_at": now,
            "updated_at": now,
            "priority": priority,
        }
        insert_job = pg_insert(jobs).values(values)
        # the expression must match ux_jobs_pending's (the stubs only allow plain columns)
        target: list[Any] = [jobs.c.kind, text("coalesce(game_id::text, '')"), jobs.c.key]
        # asked again while queued: it takes the more urgent priority (a player's picture
        # overtakes the batch that queued it), and with `reschedule` the new time
        lifted: dict[str, Any] = {
            "priority": func.least(jobs.c.priority, insert_job.excluded.priority),
            "updated_at": now,
        }
        if reschedule:
            lifted["run_after"] = insert_job.excluded.run_after
        statement = insert_job.on_conflict_do_update(
            index_elements=target,
            index_where=_PENDING_SQL,
            set_=lifted,
            where=jobs.c.status == "queued",
        )
        await self.conn.execute(statement)

    async def claim(
        self, now: datetime, stale_before: datetime, kinds: Collection[JobKind] | None = None
    ) -> Job | None:
        due = (
            select(jobs.c.id)
            .where(
                or_(
                    (jobs.c.status == "queued") & (jobs.c.run_after <= now),
                    (jobs.c.status == "running") & (jobs.c.updated_at < stale_before),
                )
            )
            .order_by(jobs.c.priority, jobs.c.run_after, jobs.c.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if kinds is not None:
            due = due.where(jobs.c.kind.in_(list(kinds)))
        row = (await self.conn.execute(due)).first()
        if row is None:
            return None
        claimed = (
            update(jobs)
            .where(jobs.c.id == row[0])
            .values(status="running", attempts=jobs.c.attempts + 1, updated_at=now)
            .returning(*jobs.c)
        )
        return Job.model_validate((await self.conn.execute(claimed)).one()._asdict())

    async def get(self, id: UUID) -> Job | None:
        row = (await self.conn.execute(select(jobs).where(jobs.c.id == id))).first()
        return Job.model_validate(row._asdict()) if row else None

    @staticmethod
    def _matching(query: Any, status: JobStatus | None, kind: JobKind | None) -> Any:
        if status is not None:
            query = query.where(jobs.c.status == status)
        if kind is not None:
            query = query.where(jobs.c.kind == kind)
        return query

    async def page(
        self, status: JobStatus | None, kind: JobKind | None, limit: int, offset: int
    ) -> list[Job]:
        query = self._matching(select(jobs), status, kind).order_by(
            jobs.c.created_at.desc(), jobs.c.id.desc()
        )
        rows = await self.conn.execute(query.limit(limit).offset(offset))
        return [Job.model_validate(r._asdict()) for r in rows]

    async def count(self, status: JobStatus | None, kind: JobKind | None) -> int:
        query = self._matching(select(func.count()).select_from(jobs), status, kind)
        return int((await self.conn.execute(query)).scalar_one())

    async def requeue(self, id: UUID, now: datetime) -> bool:
        """Never beside an unfinished twin (one unfinished job per kind, game and key)."""
        twin = aliased(jobs)
        pending = exists().where(
            twin.c.kind == jobs.c.kind,
            twin.c.key == jobs.c.key,
            twin.c.game_id.is_not_distinct_from(jobs.c.game_id),
            twin.c.status.in_(["queued", "running"]),
        )
        result = await self.conn.execute(
            update(jobs)
            .where(jobs.c.id == id, jobs.c.status == "failed", not_(pending))
            .values(status="queued", attempts=0, run_after=now, updated_at=now)
        )
        return bool(result.rowcount)

    async def remove(self, id: UUID) -> bool:
        result = await self.conn.execute(
            delete(jobs).where(jobs.c.id == id, jobs.c.status == "queued")
        )
        return bool(result.rowcount)

    async def cancel_queued(self, kind: JobKind, key_prefix: str, min_priority: int) -> int:
        gone = delete(jobs).where(
            jobs.c.kind == kind,
            jobs.c.status == "queued",
            jobs.c.key.startswith(key_prefix, autoescape=True),
            jobs.c.priority >= min_priority,
        )
        return (await self.conn.execute(gone)).rowcount

    async def unfinished(self, kind: JobKind, key_prefix: str) -> list[str]:
        rows = await self.conn.execute(
            select(jobs.c.key)
            .where(
                jobs.c.kind == kind,
                jobs.c.status.in_(("queued", "running")),
                jobs.c.key.startswith(key_prefix, autoescape=True),
            )
            .order_by(jobs.c.key)
        )
        return [r[0] for r in rows]

    async def failed(self, kind: JobKind, key_prefix: str) -> list[Job]:
        newest = (
            select(jobs)
            .where(jobs.c.kind == kind, jobs.c.key.startswith(key_prefix, autoescape=True))
            .order_by(jobs.c.key, jobs.c.created_at.desc())
            .ext(distinct_on(jobs.c.key))  # Postgres: the newest job per key
            .subquery()
        )
        rows = await self.conn.execute(
            select(newest).where(newest.c.status == "failed").order_by(newest.c.key)
        )
        return [Job.model_validate(r._asdict()) for r in rows]

    async def _set(self, id: UUID, **values: Any) -> None:
        await self.conn.execute(update(jobs).where(jobs.c.id == id).values(**values))

    async def finish(self, id: UUID, now: datetime) -> None:
        await self._set(id, status="done", updated_at=now)

    async def retry(
        self, id: UUID, run_after: datetime, error: str, now: datetime, *, refund: bool = False
    ) -> None:
        attempts = jobs.c.attempts - 1 if refund else jobs.c.attempts
        await self._set(
            id,
            status="queued",
            run_after=run_after,
            last_error=error[:MAX_ERROR],
            updated_at=now,
            attempts=attempts,
        )

    async def give_up(self, id: UUID, error: str, now: datetime) -> None:
        await self._set(id, status="failed", last_error=error[:MAX_ERROR], updated_at=now)

    async def counts(self, now: datetime) -> JobCounts:
        query = select(jobs.c.status, func.count()).group_by(jobs.c.status)
        by_status = {r[0]: r[1] for r in await self.conn.execute(query)}
        due = select(func.min(jobs.c.run_after)).where(
            jobs.c.status == "queued", jobs.c.run_after <= now
        )
        oldest = (await self.conn.execute(due)).scalar_one()
        return JobCounts(
            queued=by_status.get("queued", 0),
            running=by_status.get("running", 0),
            failed=by_status.get("failed", 0),
            oldest_queued_seconds=int((now - oldest).total_seconds()) if oldest else 0,
        )
