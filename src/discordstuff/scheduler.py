import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from discordstuff.errors import describe_exception
from discordstuff.jobs.base import Job
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScheduledJob:
    job: Job
    interval_seconds: int


class JobScheduler:
    """Runs each Job in its own loop on its own interval, so a slow or failing
    Job can never delay or stop another."""

    def __init__(
        self,
        scheduled_jobs: list[ScheduledJob],
        notifier: Notifier,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._scheduled_jobs = scheduled_jobs
        self._notifier = notifier
        self._sleep = sleep

    async def run_forever(self) -> None:
        if not self._scheduled_jobs:
            logger.warning("No jobs enabled - set ENABLED_JOBS to run any")
            return
        await asyncio.gather(
            *(self._run_on_interval(scheduled) for scheduled in self._scheduled_jobs)
        )

    async def _run_on_interval(self, scheduled: ScheduledJob) -> None:
        while True:
            await self._run_job_safely(scheduled.job)
            await self._sleep(scheduled.interval_seconds)

    async def _run_job_safely(self, job: Job) -> None:
        started = time.monotonic()
        logger.info("Job '%s' starting", job.name)
        try:
            await job.run(self._notifier)
        except Exception as exc:
            logger.exception("Job '%s' failed after %.1fs", job.name, time.monotonic() - started)
            await self._alert(
                Notification(title=f"Job '{job.name}' failed", body=describe_exception(exc))
            )
            return
        logger.info("Job '%s' finished in %.1fs", job.name, time.monotonic() - started)

    async def _alert(self, notification: Notification) -> None:
        # An alert that can't be sent must not take the scheduler loop down with
        # it - the failure is already in the logs, and the next run still happens.
        try:
            await self._notifier.send_error(notification)
        except Exception:
            logger.exception("Failed to send failure alert %r", notification.title)
