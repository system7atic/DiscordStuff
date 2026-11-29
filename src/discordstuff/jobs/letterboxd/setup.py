"""Builds the Letterboxd job and registers its commands. Called from main only
when `letterboxd` is an Enabled job, so with it off nothing here runs."""

from datetime import UTC, datetime

import asyncpg

from discordstuff.config import Config
from discordstuff.jobs.letterboxd.client import LetterboxdClient
from discordstuff.jobs.letterboxd.discord.commands import (
    register_letterboxd_commands,
    register_letterboxd_test_command,
)
from discordstuff.jobs.letterboxd.discord.publisher import DiscordActivityPublisher
from discordstuff.jobs.letterboxd.job import LetterboxdJob
from discordstuff.notifications.base import Notifier
from discordstuff.notifications.discord.client import DiscordClient
from discordstuff.repository.letterboxd.followed_members import FollowedMemberRepository
from discordstuff.repository.letterboxd.subscribers import LetterboxdSubscriberRepository
from discordstuff.scheduler import ScheduledJob


def utc_now() -> datetime:
    return datetime.now(UTC)


def build_letterboxd_job(
    config: Config, pool: asyncpg.Pool, discord_client: DiscordClient, notifier: Notifier
) -> ScheduledJob:
    """Must run before the Discord client starts, so its commands are in the
    tree when it syncs."""
    letterboxd_subscribers = LetterboxdSubscriberRepository(pool)
    publisher = DiscordActivityPublisher(
        discord_client, config.discord_channel_id, letterboxd_subscribers
    )
    job = LetterboxdJob(
        client=LetterboxdClient(),
        members=FollowedMemberRepository(pool),
        publisher=publisher,
        clock=utc_now,
    )
    register_letterboxd_commands(
        discord_client.tree,
        discord_client.guild,
        job,
        letterboxd_subscribers,
        publisher,
        notifier,
    )
    if config.is_dev:
        register_letterboxd_test_command(discord_client.tree, discord_client.guild)
    return ScheduledJob(job, config.letterboxd_interval_seconds)
