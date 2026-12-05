import asyncio

import httpx

from discordstuff.errors import describe_exception
from discordstuff.scheduler import JobScheduler, ScheduledJob


class FailingJob:
    name = "cineplex"

    def __init__(self, exc: Exception):
        self._exc = exc

    async def run(self, notifier):
        raise self._exc


class RecordingNotifier:
    def __init__(self):
        self.errors = []

    async def send_bookable_movies(self, theatre_movies):
        pass

    async def send_error(self, notification):
        self.errors.append(notification)


class BrokenAlertNotifier(RecordingNotifier):
    async def send_error(self, notification):
        raise RuntimeError("Discord is down too")


def test_describe_exception_includes_type_and_message():
    assert describe_exception(ValueError("bad value")) == "ValueError: bad value"


def test_describe_exception_falls_back_to_type_for_an_empty_message():
    assert describe_exception(httpx.ConnectError("")) == "ConnectError"


async def test_failed_job_sends_an_alert_naming_the_exception():
    notifier = RecordingNotifier()
    scheduler = JobScheduler(scheduled_jobs=[], notifier=notifier)

    await scheduler._run_job_safely(FailingJob(httpx.ConnectError("")))

    [alert] = notifier.errors
    assert alert.title == "Job 'cineplex' failed"
    assert alert.body == "ConnectError"


async def test_failure_to_send_an_alert_does_not_propagate():
    scheduler = JobScheduler(scheduled_jobs=[], notifier=BrokenAlertNotifier())

    await scheduler._run_job_safely(FailingJob(RuntimeError("boom")))


class CountingJob:
    def __init__(self, name: str):
        self.name = name
        self.runs = 0

    async def run(self, notifier):
        self.runs += 1


class HangingJob:
    """A Job whose run never finishes, like one stuck on a slow request."""

    name = "letterboxd"

    def __init__(self):
        self.started = False

    async def run(self, notifier):
        self.started = True
        await asyncio.Event().wait()


class FailingCountingJob(CountingJob):
    async def run(self, notifier):
        self.runs += 1
        raise RuntimeError("feed is down")


class RecordingSleep:
    """Stands in for asyncio.sleep: records each requested delay, returning at
    once for the first `free_sleeps` calls and blocking forever after that."""

    def __init__(self, free_sleeps: int = 0):
        self.delays: list[float] = []
        self._free_sleeps = free_sleeps

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)
        if len(self.delays) > self._free_sleeps:
            await asyncio.Event().wait()
        await asyncio.sleep(0)


async def _run_briefly(scheduler: JobScheduler, ticks: int = 50) -> None:
    task = asyncio.create_task(scheduler.run_forever())
    for _ in range(ticks):
        await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def test_each_job_waits_its_own_interval_between_runs():
    cineplex, letterboxd = CountingJob("cineplex"), CountingJob("letterboxd")
    sleep = RecordingSleep()
    scheduler = JobScheduler(
        scheduled_jobs=[ScheduledJob(cineplex, 3600), ScheduledJob(letterboxd, 1800)],
        notifier=RecordingNotifier(),
        sleep=sleep,
    )

    await _run_briefly(scheduler)

    assert (cineplex.runs, letterboxd.runs) == (1, 1)
    assert sorted(sleep.delays) == [1800, 3600]


async def test_a_hanging_job_does_not_delay_another():
    cineplex, hanging = CountingJob("cineplex"), HangingJob()
    scheduler = JobScheduler(
        scheduled_jobs=[ScheduledJob(hanging, 1800), ScheduledJob(cineplex, 3600)],
        notifier=RecordingNotifier(),
        sleep=RecordingSleep(free_sleeps=2),
    )

    await _run_briefly(scheduler)

    assert hanging.started
    assert cineplex.runs == 3


async def test_a_failing_job_keeps_running_and_does_not_stop_another():
    cineplex, failing = CountingJob("cineplex"), FailingCountingJob("letterboxd")
    notifier = RecordingNotifier()
    scheduler = JobScheduler(
        scheduled_jobs=[ScheduledJob(failing, 1800), ScheduledJob(cineplex, 3600)],
        notifier=notifier,
        sleep=RecordingSleep(free_sleeps=2),
    )

    await _run_briefly(scheduler)

    assert failing.runs >= 2
    assert cineplex.runs >= 2
    assert [alert.title for alert in notifier.errors][:2] == ["Job 'letterboxd' failed"] * 2
