"""Builds the Japan flights job and registers its commands. Called from
job_registry only when `japan-flights` is an Enabled job, so with it off nothing
here runs."""

from datetime import UTC, datetime

import asyncpg

from discordstuff.config import Config
from discordstuff.jobs.japan_flights.client import DealSiteClient
from discordstuff.jobs.japan_flights.discord.commands import (
    register_japan_flights_commands,
    register_japan_flights_test_command,
)
from discordstuff.jobs.japan_flights.discord.publisher import DiscordDealPublisher
from discordstuff.jobs.japan_flights.job import JapanFlightsJob
from discordstuff.notifications.discord.client import DiscordClient
from discordstuff.repository.japan_flights.seen_posts import SeenPostRepository
from discordstuff.repository.japan_flights.subscribers import JapanFlightSubscriberRepository
from discordstuff.scheduler import ScheduledJob


def utc_now() -> datetime:
    return datetime.now(UTC)


def build_japan_flights_job(
    config: Config, pool: asyncpg.Pool, discord_client: DiscordClient
) -> ScheduledJob:
    """Must run before the Discord client starts, so its commands are in the
    tree when it syncs."""
    japan_flight_subscribers = JapanFlightSubscriberRepository(pool)
    job = JapanFlightsJob(
        fetcher=DealSiteClient(clock=utc_now),
        seen=SeenPostRepository(pool),
        publisher=DiscordDealPublisher(
            discord_client, config.discord_channel_id, japan_flight_subscribers
        ),
        clock=utc_now,
    )
    register_japan_flights_commands(
        discord_client.tree, discord_client.guild, japan_flight_subscribers
    )
    if config.is_dev:
        register_japan_flights_test_command(discord_client.tree, discord_client.guild)
    return ScheduledJob(job, config.japan_flights_interval_seconds)
