"""The background jobs, for the admin: a paged list by status and kind, retrying a job
that gave up, and cancelling one still waiting."""

from dataclasses import dataclass
from typing import get_args
from uuid import UUID

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.memory import Job, JobKind, JobStatus
from taleweaver_server.domain.models import User
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

from .admin import audit, require_admin
from .paging import Paging, page_of

STATUSES: tuple[JobStatus, ...] = get_args(JobStatus)
KINDS: tuple[JobKind, ...] = get_args(JobKind)
NOT_FAILED = "Only a job that gave up can be retried (and not while its twin is waiting)."
NOT_QUEUED = "Only a job still waiting can be cancelled."


@dataclass(frozen=True)
class JobsView:
    jobs: list[Job]
    paging: Paging
    counts: dict[JobStatus, int]  # of the chosen kind (or all kinds), every status


class JobsPage:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(
        self,
        admin: User,
        status: JobStatus | None = None,
        kind: JobKind | None = None,
        page: int = 1,
    ) -> JobsView:
        require_admin(admin)
        async with self._uow_factory() as uow:
            counts = {s: await uow.jobs.count(s, kind) for s in STATUSES}
            total = counts[status] if status else sum(counts.values())
            paging = page_of(page, total)
            jobs = await uow.jobs.page(status, kind, paging.size, paging.offset)
            return JobsView(jobs, paging, counts)


class RetryJob:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, id: UUID) -> None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            if not await uow.jobs.requeue(id, self._clock()):
                raise DomainError(NOT_FAILED)
            await audit(uow, self._clock, admin, "retry_job", str(id))
            await uow.commit()


class CancelJob:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, id: UUID) -> None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            if not await uow.jobs.remove(id):
                raise DomainError(NOT_QUEUED)
            await audit(uow, self._clock, admin, "cancel_job", str(id))
            await uow.commit()
