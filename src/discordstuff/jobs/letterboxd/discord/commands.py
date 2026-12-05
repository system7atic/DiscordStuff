"""Slash commands for the Letterboxd job. Registered only when `letterboxd` is
an Enabled job, and independent of the Cineplex commands."""

import logging
from typing import Protocol

import discord
from discord import app_commands

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.discord.messages import build_activity_messages
from discordstuff.jobs.letterboxd.discord.publisher import (
    DiscordActivityPublisher,
    StarIconProvider,
)
from discordstuff.jobs.letterboxd.discord.replies import (
    BLANK_FILM_TITLE_REPLY,
    BOT_USER_REPLY,
    NOT_ADMIN_REPLY,
    film_reply,
    follow_announcement,
    follow_reply,
    followed_members_reply,
    not_announced_note,
    not_linked_reply,
    profile_reply,
    refresh_reply,
    unfollow_announcement,
    unfollowed_reply,
)
from discordstuff.jobs.letterboxd.discord.samples import sample_activities
from discordstuff.jobs.letterboxd.film_search import FilmOutcome, FilmQuery
from discordstuff.jobs.letterboxd.job import LetterboxdJob
from discordstuff.jobs.letterboxd.outcomes import FollowStatus
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# Letterboxd usernames are at most 30 characters; the slack allows for pasted
# spaces. Discord enforces it, so a huge paste can't overflow a reply.
MAX_USERNAME_INPUT_LENGTH = 40
UsernameInput = app_commands.Range[str, 1, MAX_USERNAME_INPUT_LENGTH]
# Enough for any real film title, short enough that a reply can't overflow.
MAX_FILM_TITLE_LENGTH = 100
FilmTitleInput = app_commands.Range[str, 1, MAX_FILM_TITLE_LENGTH]
# Letterboxd's earliest films are from the late 1870s (The Horse in Motion,
# 1878); the latest is far enough ahead for any announced film.
FIRST_FILM_YEAR, LAST_FILM_YEAR = 1870, 2100
FilmYearInput = app_commands.Range[int, FIRST_FILM_YEAR, LAST_FILM_YEAR]
# Replies name Discord users as <@id> mentions, which mustn't ping them.
NO_PINGS = discord.AllowedMentions.none()


class LetterboxdSubscriberStore(Protocol):
    async def add(self, user_id: int) -> None: ...
    async def remove(self, user_id: int) -> None: ...


class FilmFinder(Protocol):
    async def find(self, query: FilmQuery) -> FilmOutcome: ...


def register_letterboxd_commands(
    tree: app_commands.CommandTree,
    guild: discord.Object,
    job: LetterboxdJob,
    letterboxd_subscribers: LetterboxdSubscriberStore,
    publisher: DiscordActivityPublisher,
    notifier: Notifier,
    admin_ids: frozenset[int],
) -> None:
    """Following and unfollowing are limited to `admin_ids` (ADMIN_LIST); every
    other command is open to everyone. Every command is visible to everyone."""
    _register_admin_commands(tree, guild, job, publisher, notifier, admin_ids)
    _register_subscription_commands(tree, guild, letterboxd_subscribers)
    _register_member_commands(tree, guild, job, notifier)


def _register_admin_commands(
    tree: app_commands.CommandTree,
    guild: discord.Object,
    job: LetterboxdJob,
    publisher: DiscordActivityPublisher,
    notifier: Notifier,
    admin_ids: frozenset[int],
) -> None:
    """Follow and unfollow. Both reply privately and announce a success in the
    channel, so a failed or refused attempt is never posted publicly."""

    async def _refuse_non_admin(interaction: discord.Interaction) -> bool:
        if interaction.user.id in admin_ids:
            return False
        logger.info(
            "Refused /%s from non-admin %s",
            interaction.command.qualified_name if interaction.command else "unknown",
            interaction.user.id,
        )
        await interaction.response.send_message(NOT_ADMIN_REPLY, ephemeral=True)
        return True

    async def _announce(content: str, what_happened: str) -> bool:
        """The change is already stored, so a failed announcement mustn't turn
        into an error reply: a retry would only say it's already done."""
        try:
            await publisher.announce(content)
        except Exception as exc:
            logger.exception("%s but couldn't announce it", what_happened)
            await notifier.send_error(
                Notification(
                    title=f"{what_happened} but couldn't announce it",
                    body=describe_exception(exc),
                )
            )
            return False
        return True

    @tree.command(
        name="follow-letterboxd-member",
        description="Admins: follow a Letterboxd member and link them to their Discord user",
        guild=guild,
    )
    @app_commands.describe(
        username="Their Letterboxd username, as in letterboxd.com/<username>",
        user="The Discord user who is this Letterboxd member",
    )
    async def follow(
        interaction: discord.Interaction, username: UsernameInput, user: discord.Member
    ) -> None:
        if await _refuse_non_admin(interaction):
            return
        if user.bot:
            await interaction.response.send_message(BOT_USER_REPLY, ephemeral=True)
            return
        # Fetching the feed can overrun Discord's 3-second reply window.
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await job.follow(username, user.id)
        reply = follow_reply(outcome)
        if outcome.status is FollowStatus.FOLLOWED and not await _announce(
            follow_announcement(outcome),
            f"Followed Letterboxd member '{outcome.username}'",
        ):
            reply += not_announced_note("follow")
        await interaction.followup.send(reply, ephemeral=True, allowed_mentions=NO_PINGS)

    @tree.command(
        name="unfollow-letterboxd-member",
        description="Admins: stop following a Discord user's Letterboxd diary",
        guild=guild,
    )
    @app_commands.describe(user="The Discord user to unfollow on Letterboxd")
    async def unfollow(interaction: discord.Interaction, user: discord.User) -> None:
        if await _refuse_non_admin(interaction):
            return
        # Waits for any running poll to finish, which can take a while.
        await interaction.response.defer(ephemeral=True, thinking=True)
        username = await job.unfollow(user.id)
        if username is None:
            reply = not_linked_reply(user.id)
        else:
            reply = unfollowed_reply(username, user.id)
            if not await _announce(
                unfollow_announcement(username, user.id),
                f"Unfollowed Letterboxd member '{username}'",
            ):
                reply += not_announced_note("unfollow")
        await interaction.followup.send(reply, ephemeral=True, allowed_mentions=NO_PINGS)


def _register_subscription_commands(
    tree: app_commands.CommandTree,
    guild: discord.Object,
    letterboxd_subscribers: LetterboxdSubscriberStore,
) -> None:
    @tree.command(
        name="subscribe-letterboxd",
        description="Get @mentioned about every followed member's new Letterboxd activity",
        guild=guild,
    )
    async def subscribe(interaction: discord.Interaction) -> None:
        await letterboxd_subscribers.add(interaction.user.id)
        await interaction.response.send_message(
            "You'll be @mentioned about new Letterboxd activity from every followed member.",
            ephemeral=True,
        )

    @tree.command(
        name="unsubscribe-letterboxd",
        description="Stop being @mentioned about Letterboxd activity",
        guild=guild,
    )
    async def unsubscribe(interaction: discord.Interaction) -> None:
        await letterboxd_subscribers.remove(interaction.user.id)
        await interaction.response.send_message(
            "You won't be @mentioned about Letterboxd activity any more.", ephemeral=True
        )


def _register_member_commands(
    tree: app_commands.CommandTree,
    guild: discord.Object,
    job: LetterboxdJob,
    notifier: Notifier,
) -> None:
    """Commands about Followed members, named by their Discord user."""

    @tree.command(
        name="followed-letterboxd-members",
        description="List the Letterboxd members whose diaries are posted here",
        guild=guild,
    )
    async def followed_members(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            followed_members_reply(await job.followed_members()), allowed_mentions=NO_PINGS
        )

    @tree.command(
        name="refresh-letterboxd",
        description="Check a Discord user's Letterboxd diary now and post anything new",
        guild=guild,
    )
    @app_commands.describe(user="The Discord user whose Letterboxd diary to check")
    async def refresh(interaction: discord.Interaction, user: discord.User) -> None:
        # Fetching can overrun the 3-second window, and may wait on a poll.
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await job.refresh(user.id, notifier)
        await interaction.followup.send(
            refresh_reply(outcome), ephemeral=True, allowed_mentions=NO_PINGS
        )

    @tree.command(
        name="letterboxd-user",
        description="Show a Discord user's Letterboxd profile page",
        guild=guild,
    )
    @app_commands.describe(user="The Discord user whose Letterboxd profile to show")
    async def letterboxd_user(interaction: discord.Interaction, user: discord.User) -> None:
        member = await job.member_for(user.id)
        if member is None:
            await interaction.response.send_message(
                not_linked_reply(user.id), ephemeral=True, allowed_mentions=NO_PINGS
            )
            return
        await interaction.response.send_message(profile_reply(member.username))


def register_film_command(
    tree: app_commands.CommandTree, guild: discord.Object, films: FilmFinder
) -> None:
    """Registered only when OMDB_API_KEY is set, since finding a film by title
    needs OMDb."""

    @tree.command(name="film", description="Link a film's Letterboxd page", guild=guild)
    @app_commands.describe(
        title="The film's title, or part of it",
        year="Its release year, to pick between films with the same title",
    )
    async def film(
        interaction: discord.Interaction, title: FilmTitleInput, year: FilmYearInput | None = None
    ) -> None:
        query = FilmQuery(title, year)
        if query.is_blank:
            await interaction.response.send_message(BLANK_FILM_TITLE_REPLY, ephemeral=True)
            return
        # OMDb then Letterboxd can overrun Discord's 3-second reply window.
        await interaction.response.defer(thinking=True)
        outcome = await films.find(query)
        logger.info("/film %r: %s", query.describe(), outcome.describe())
        await interaction.followup.send(film_reply(outcome, query), allowed_mentions=NO_PINGS)


def register_letterboxd_test_command(
    tree: app_commands.CommandTree, guild: discord.Object, star_icons: StarIconProvider
) -> None:
    @tree.command(
        name="test-letterboxd",
        description="Preview the Letterboxd activity card layout with fabricated sample data",
        guild=guild,
    )
    async def test_letterboxd(interaction: discord.Interaction) -> None:
        # Looking the star emojis up (or uploading them) can take a moment.
        await interaction.response.defer(ephemeral=True, thinking=True)
        messages = build_activity_messages(
            sample_activities(), [interaction.user.id], await star_icons.get()
        )
        for message in messages:
            await interaction.followup.send(**message.to_send_kwargs(), ephemeral=True)
