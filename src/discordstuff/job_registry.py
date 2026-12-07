"""Every Job this bot can run, by the name ENABLED_JOBS uses for it. Each name
is the Job's own `name`, so it's written in one place."""

from collections.abc import Callable
from dataclasses import dataclass

import asyncpg

from discordstuff.config import Config
from discordstuff.jobs.cineplex.client import CineplexClient
from discordstuff.jobs.cineplex.job import CineplexJob
from discordstuff.jobs.japan_flights.job import JapanFlightsJob
from discordstuff.jobs.japan_flights.setup import build_japan_flights_job
from discordstuff.jobs.letterboxd.job import LetterboxdJob
from discordstuff.jobs.letterboxd.setup import build_letterboxd_job
from discordstuff.notifications.discord.notifier import DiscordNotifier
from discordstuff.repository.cineplex.notified_movies import NotifiedMovieRepository
from discordstuff.scheduler import ScheduledJob


@dataclass(frozen=True)
class JobDependencies:
    """What the Jobs' builders need between them."""

    config: Config
    pool: asyncpg.Pool
    # Shared so the Cineplex job and /get-bookable-movies reuse one API key.
    cineplex_client: CineplexClient
    notifier: DiscordNotifier


def _build_cineplex(deps: JobDependencies) -> ScheduledJob:
    job = CineplexJob(deps.cineplex_client, NotifiedMovieRepository(deps.pool))
    return ScheduledJob(job, deps.config.job_interval_seconds)


def _build_letterboxd(deps: JobDependencies) -> ScheduledJob:
    return build_letterboxd_job(deps.config, deps.pool, deps.notifier.discord_client, deps.notifier)


def _build_japan_flights(deps: JobDependencies) -> ScheduledJob:
    return build_japan_flights_job(deps.config, deps.pool, deps.notifier.discord_client)


# In the order they're built, which is the order their commands register in.
JOB_BUILDERS: dict[str, Callable[[JobDependencies], ScheduledJob]] = {
    CineplexJob.name: _build_cineplex,
    LetterboxdJob.name: _build_letterboxd,
    JapanFlightsJob.name: _build_japan_flights,
}


def check_enabled_jobs(enabled_jobs: frozenset[str]) -> None:
    """Refuses any name that isn't a Job, so a typo (such as "japan_flights")
    stops the bot at startup instead of silently leaving a Job off."""
    unknown = enabled_jobs - JOB_BUILDERS.keys()
    if unknown:
        raise ValueError(
            f"ENABLED_JOBS has unknown job names {', '.join(sorted(unknown))}; "
            f"known jobs are {', '.join(JOB_BUILDERS)}"
        )


def build_enabled_jobs(deps: JobDependencies) -> list[ScheduledJob]:
    """Must run before the Discord client starts, so every Job's commands are in
    the tree when it syncs."""
    return [build(deps) for name, build in JOB_BUILDERS.items() if name in deps.config.enabled_jobs]
