import asyncio

from taleweaver_server.entrypoints.worker import run_worker


class Runner:
    """Finishes a job, then asks the worker to stop while the next one runs."""

    def __init__(self, stopping: asyncio.Event) -> None:
        self.stopping, self.runs, self.finished = stopping, 0, 0

    async def execute(self) -> bool:
        self.runs += 1
        if self.runs == 2:
            self.stopping.set()  # SIGTERM arrives mid-job
            await asyncio.sleep(0.01)
        self.finished += 1
        return True


async def test_worker_stops_after_the_current_job() -> None:
    stopping = asyncio.Event()
    runner = Runner(stopping)
    await asyncio.wait_for(run_worker(runner, stopping, poll_seconds=0.01), timeout=2)
    assert (runner.runs, runner.finished) == (2, 2)


async def test_worker_sleeps_when_idle_and_still_stops() -> None:
    stopping = asyncio.Event()

    class Idle:
        calls = 0

        async def execute(self) -> bool:
            Idle.calls += 1
            if Idle.calls == 3:
                stopping.set()
            return False

    await asyncio.wait_for(run_worker(Idle(), stopping, poll_seconds=0.01), timeout=2)
    assert Idle.calls == 3


async def test_a_failing_job_run_does_not_stop_the_worker() -> None:
    stopping = asyncio.Event()

    class Flaky:
        calls = 0

        async def execute(self) -> bool:
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise ConnectionError("the database restarted")
            if Flaky.calls == 3:
                stopping.set()
            return True

    await asyncio.wait_for(run_worker(Flaky(), stopping, poll_seconds=0.01), timeout=2)
    assert Flaky.calls == 3


def test_worker_kinds_option_is_parsed_and_rejects_unknown_kinds() -> None:
    import pytest
    from taleweaver_server.entrypoints.worker import parse_kinds

    assert parse_kinds([]) is None  # every kind, as before
    assert parse_kinds(["--kinds", "memory_pass,embed, recap"]) == {"memory_pass", "embed", "recap"}
    assert parse_kinds(["--kinds", "picture"]) == {"picture"}
    with pytest.raises(SystemExit):
        parse_kinds(["--kinds", "picture,dance"])
    with pytest.raises(SystemExit):
        parse_kinds(["--kinds", ""])
