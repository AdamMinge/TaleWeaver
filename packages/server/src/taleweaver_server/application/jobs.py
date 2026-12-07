"""Running background jobs: claim one, hand it to its kind's handler, settle the outcome.

A handler that can't run yet (spend limit reached, the game not idle) raises `Postpone`,
which reschedules without using an attempt. Any other failure retries with backoff, then
gives up.
"""

import logging
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import get_args

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.memory import Job, JobKind
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_DELAYS = (60, 300, 1800)  # seconds before attempt 2, 3, …
STALE_MINUTES = 10  # a running job untouched this long was abandoned (a worker died)

Handler = Callable[[Job], Awaitable[None]]


class Postpone(Exception):  # noqa: N818 - a signal, not an error
    """Run this job again at `until`, without counting the attempt."""

    def __init__(self, until: datetime) -> None:
        super().__init__(f"postponed until {until.isoformat()}")
        self.until = until


@dataclass
class Pause:
    """Shared by a runner and its handlers: while `until` is ahead, claim none of `kinds`
    (the service those jobs need is down, so trying each one would only waste time)."""

    until: datetime | None = None
    kinds: frozenset[JobKind] = frozenset({"picture"})

    def holds(self, now: datetime) -> bool:
        return self.until is not None and now < self.until


def _error_text(error: Exception) -> str:
    """What to keep about a failure: its type, and a domain message (written for people)."""
    name = type(error).__name__
    return f"{name}: {error}" if isinstance(error, DomainError) else name


class RunNextJob:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        handlers: Mapping[JobKind, Handler],
        clock: Clock,
        *,
        kinds: Collection[JobKind] | None = None,
        pause: Pause | None = None,
    ) -> None:
        self._uow_factory, self._handlers, self._clock = uow_factory, handlers, clock
        # only kinds it can run: the rest wait for a worker that can (never "no handler")
        wanted = set(get_args(JobKind)) if kinds is None else set(kinds)
        self._kinds: set[JobKind] = wanted & set(handlers)
        self._pause = pause or Pause()

    async def execute(self) -> bool:
        """Run one due job of `kinds` that it has a handler for; False when there was
        nothing to do or the runner is paused."""
        now = self._clock()
        kinds = self._kinds - self._pause.kinds if self._pause.holds(now) else self._kinds
        if not kinds:
            return False
        async with self._uow_factory() as uow:
            job = await uow.jobs.claim(now, now - timedelta(minutes=STALE_MINUTES), kinds)
            await uow.commit()
        if job is None:
            return False
        handler = self._handlers[job.kind]
        try:
            await handler(job)
        except Postpone as wait:
            await self._settle(job, "postpone", "postponed", until=wait.until)
        except Exception as error:
            log.exception("job %s (%s) failed on attempt %d", job.id, job.kind, job.attempts)
            if job.attempts < MAX_ATTEMPTS:
                delay = RETRY_DELAYS[min(job.attempts, len(RETRY_DELAYS)) - 1]
                until = self._clock() + timedelta(seconds=delay)
                await self._settle(job, "retry", _error_text(error), until=until)
            else:
                await self._settle(job, "give_up", _error_text(error))
        else:
            await self._settle(job, "finish", "")
        return True

    async def _settle(
        self, job: Job, outcome: str, error: str, *, until: datetime | None = None
    ) -> None:
        now = self._clock()
        async with self._uow_factory() as uow:
            if outcome == "finish":
                await uow.jobs.finish(job.id, now)
            elif outcome == "give_up":
                await uow.jobs.give_up(job.id, error, now)
            else:
                assert until is not None
                await uow.jobs.retry(job.id, until, error, now, refund=outcome == "postpone")
            await uow.commit()
