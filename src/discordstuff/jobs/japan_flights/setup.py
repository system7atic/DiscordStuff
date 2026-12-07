"""Builds the Japan flights job and registers its commands. Called from main only
when `japan-flights` is an Enabled job, so with it off nothing here runs."""

import asyncpg

from discordstuff.config import Config
from discordstuff.jobs.japan_flights.client import DealFeedClient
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


def build_japan_flights_job(
    config: Config, pool: asyncpg.Pool, discord_client: DiscordClient
) -> ScheduledJob:
    """Must run before the Discord client starts, so its commands are in the
    tree when it syncs."""
    subscribers = JapanFlightSubscriberRepository(pool)
    job = JapanFlightsJob(
        client=DealFeedClient(),
        seen=SeenPostRepository(pool),
        publisher=DiscordDealPublisher(discord_client, config.discord_channel_id, subscribers),
    )
    register_japan_flights_commands(discord_client.tree, discord_client.guild, subscribers)
    if config.is_dev:
        register_japan_flights_test_command(discord_client.tree, discord_client.guild)
    return ScheduledJob(job, config.japan_flights_interval_seconds)
