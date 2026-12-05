"""Builds the Letterboxd job and registers its commands. Called from main only
when `letterboxd` is an Enabled job, so with it off nothing here runs."""

import logging
from datetime import UTC, datetime

import asyncpg

from discordstuff.config import Config
from discordstuff.jobs.letterboxd.client import LetterboxdClient
from discordstuff.jobs.letterboxd.discord.commands import (
    register_film_command,
    register_letterboxd_commands,
    register_letterboxd_test_command,
)
from discordstuff.jobs.letterboxd.discord.display_names import GuildDisplayNames
from discordstuff.jobs.letterboxd.discord.publisher import DiscordActivityPublisher
from discordstuff.jobs.letterboxd.discord.star_icons import StarIconSource
from discordstuff.jobs.letterboxd.film_lookup_health import FilmLookupHealth
from discordstuff.jobs.letterboxd.film_search import OmdbFilmFinder
from discordstuff.jobs.letterboxd.job import LetterboxdJob
from discordstuff.jobs.letterboxd.rate_limits import RateLimits
from discordstuff.jobs.letterboxd.second_opinion.film_ratings import FilmRatingsClient
from discordstuff.jobs.letterboxd.second_opinion.opinions import SecondOpinions
from discordstuff.notifications.base import Notifier
from discordstuff.notifications.discord.client import DiscordClient
from discordstuff.repository.letterboxd.followed_members import FollowedMemberRepository
from discordstuff.repository.letterboxd.subscribers import LetterboxdSubscriberRepository
from discordstuff.scheduler import ScheduledJob

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(UTC)


def build_letterboxd_job(
    config: Config, pool: asyncpg.Pool, discord_client: DiscordClient, notifier: Notifier
) -> ScheduledJob:
    """Must run before the Discord client starts, so its commands are in the
    tree when it syncs."""
    letterboxd_subscribers = LetterboxdSubscriberRepository(pool)
    if not config.omdb_api_key:
        logger.info(
            "OMDB_API_KEY not set: second opinions show Letterboxd's average only, "
            "and /film isn't available"
        )
    if not config.admin_list:
        logger.warning("ADMIN_LIST is empty: nobody can follow or unfollow Letterboxd members")
    star_icons = StarIconSource(discord_client)
    publisher = DiscordActivityPublisher(
        discord_client,
        config.discord_channel_id,
        letterboxd_subscribers,
        star_icons,
        GuildDisplayNames(discord_client),
    )
    # Shared, so a 429 on /film backs off polls too, and the other way round.
    limits = RateLimits(utc_now)
    job = LetterboxdJob(
        client=LetterboxdClient(),
        members=FollowedMemberRepository(pool),
        publisher=publisher,
        clock=utc_now,
        decorator=SecondOpinions(FilmRatingsClient(config.omdb_api_key)),
        limits=limits,
    )
    register_letterboxd_commands(
        discord_client.tree,
        discord_client.guild,
        job,
        letterboxd_subscribers,
        publisher,
        notifier,
        config.admin_list,
    )
    if config.omdb_api_key:
        register_film_command(
            discord_client.tree,
            discord_client.guild,
            OmdbFilmFinder(config.omdb_api_key, limits, FilmLookupHealth(notifier)),
        )
    if config.is_dev:
        register_letterboxd_test_command(discord_client.tree, discord_client.guild, star_icons)
    return ScheduledJob(job, config.letterboxd_interval_seconds)
