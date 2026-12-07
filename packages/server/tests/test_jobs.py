from datetime import timedelta

from builders import FakeClock
from fakes import MemoryStore, memory_uow_factory
from taleweaver_server.application.jobs import Pause, Postpone, RunNextJob
from taleweaver_server.domain.memory import Job


async def queued(store: MemoryStore, kind: str = "embed") -> None:
    async with memory_uow_factory(store)() as uow:
        await uow.jobs.enqueue(kind, None, kind, {}, FakeClock().now)  # type: ignore[arg-type]
        await uow.commit()


async def only_job(store: MemoryStore) -> Job:
    (job,) = store.data.jobs.values()
    return job


def runner(store: MemoryStore, clock: FakeClock, handler) -> RunNextJob:  # type: ignore[no-untyped-def]
    return RunNextJob(memory_uow_factory(store), {"embed": handler}, clock)


async def test_success_finishes() -> None:
    store, clock, seen = MemoryStore(), FakeClock(), []

    async def handle(job: Job) -> None:
        seen.append(job.kind)

    await queued(store)
    assert await runner(store, clock, handle).execute() is True
    assert seen == ["embed"] and (await only_job(store)).status == "done"


async def test_failure_retries_with_backoff_then_gives_up() -> None:
    store, clock = MemoryStore(), FakeClock()

    async def boom(job: Job) -> None:
        raise RuntimeError("model down")

    await queued(store)
    run = runner(store, clock, boom)
    start = clock.now
    await run.execute()
    job = await only_job(store)
    assert (job.status, job.attempts, job.run_after) == ("queued", 1, start + timedelta(seconds=60))
    assert job.last_error == "RuntimeError"
    clock.advance(seconds=60)
    await run.execute()
    assert (await only_job(store)).run_after == clock.now + timedelta(seconds=300)
    clock.advance(seconds=300)
    await run.execute()
    assert (await only_job(store)).status == "failed"


async def test_postpone_does_not_use_an_attempt() -> None:
    store, clock = MemoryStore(), FakeClock()
    later = FakeClock().now + timedelta(hours=1)

    async def not_yet(job: Job) -> None:
        raise Postpone(later)

    await queued(store)
    await runner(store, clock, not_yet).execute()
    job = await only_job(store)
    assert (job.status, job.attempts, job.run_after) == ("queued", 0, later)


async def test_a_kind_without_a_handler_is_left_for_a_worker_that_has_one() -> None:
    """Pictures turned off on one worker: their jobs wait, they never fail there."""
    store, clock = MemoryStore(), FakeClock()
    await queued(store, kind="recap")

    async def never(job: Job) -> None:
        raise AssertionError("not called")

    assert await runner(store, clock, never).execute() is False
    job = await only_job(store)
    assert (job.status, job.attempts) == ("queued", 0)


async def test_nothing_to_do_returns_false() -> None:
    async def never(job: Job) -> None:
        raise AssertionError("not called")

    assert await runner(MemoryStore(), FakeClock(), never).execute() is False


async def test_a_runner_limited_to_kinds_leaves_the_others() -> None:
    store, clock = MemoryStore(), FakeClock()
    await queued(store, "recap")
    ran: list[str] = []

    async def handle(job: Job) -> None:
        ran.append(job.kind)

    pictures = RunNextJob(memory_uow_factory(store), {"picture": handle}, clock, kinds={"picture"})
    assert await pictures.execute() is False
    assert ran == [] and (await only_job(store)).status == "queued"


async def test_a_paused_runner_claims_nothing_until_the_pause_ends() -> None:
    store, clock = MemoryStore(), FakeClock()
    await queued(store)
    pause = Pause(kinds=frozenset({"embed"}))
    run = RunNextJob(memory_uow_factory(store), {"embed": _ok}, clock, pause=pause)
    pause.until = clock() + timedelta(minutes=10)
    assert await run.execute() is False
    clock.advance(minutes=10)
    assert await run.execute() is True


async def test_a_pause_on_pictures_leaves_other_kinds_running() -> None:
    store, clock = MemoryStore(), FakeClock()
    await queued(store, "recap")
    pause = Pause(until=clock() + timedelta(minutes=10))  # pictures, by default
    run = RunNextJob(memory_uow_factory(store), {"recap": _ok}, clock, pause=pause)
    assert await run.execute() is True
    assert (await only_job(store)).status == "done"


async def _ok(job: Job) -> None:
    return None
