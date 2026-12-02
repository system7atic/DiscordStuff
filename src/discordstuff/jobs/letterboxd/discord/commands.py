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
    FOLLOW_NOT_ANNOUNCED_NOTE,
    INVALID_USERNAME_REPLY,
    follow_announcement,
    follow_reply,
    followed_members_reply,
    not_followed_reply,
    profile_reply,
    refresh_reply,
    unfollowed_reply,
)
from discordstuff.jobs.letterboxd.discord.samples import sample_activities
from discordstuff.jobs.letterboxd.job import LetterboxdJob, normalise_username
from discordstuff.jobs.letterboxd.outcomes import FollowOutcome, FollowStatus
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# Letterboxd usernames are at most 30 characters; the slack allows for pasted
# spaces. Discord enforces it, so a huge paste can't overflow a reply.
MAX_USERNAME_INPUT_LENGTH = 40
UsernameInput = app_commands.Range[str, 1, MAX_USERNAME_INPUT_LENGTH]


class LetterboxdSubscriberStore(Protocol):
    async def add(self, user_id: int) -> None: ...
    async def remove(self, user_id: int) -> None: ...


def register_letterboxd_commands(
    tree: app_commands.CommandTree,
    guild: discord.Object,
    job: LetterboxdJob,
    letterboxd_subscribers: LetterboxdSubscriberStore,
    publisher: DiscordActivityPublisher,
    notifier: Notifier,
) -> None:
    @tree.command(
        name="follow-letterboxd-member",
        description="Post a Letterboxd member's new diary entries in this server",
        guild=guild,
    )
    @app_commands.describe(username="Their Letterboxd username, as in letterboxd.com/<username>")
    async def follow(interaction: discord.Interaction, username: UsernameInput) -> None:
        # Fetching the feed can overrun Discord's 3-second reply window.
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await job.follow(username)
        reply = follow_reply(outcome)
        if outcome.status is FollowStatus.FOLLOWED and not await _announce(outcome):
            reply += FOLLOW_NOT_ANNOUNCED_NOTE
        await interaction.followup.send(reply, ephemeral=True)

    async def _announce(outcome: FollowOutcome) -> bool:
        """The follow is already stored, so a failed announcement mustn't turn
        into an error reply: a retry would only say "already followed"."""
        try:
            await publisher.announce(follow_announcement(outcome))
        except Exception as exc:
            logger.exception("Couldn't announce following Letterboxd member %r", outcome.username)
            await notifier.send_error(
                Notification(
                    title=f"Followed Letterboxd member '{outcome.username}' but couldn't "
                    "announce it",
                    body=describe_exception(exc),
                )
            )
            return False
        return True

    @tree.command(
        name="unfollow-letterboxd-member",
        description="Stop posting a Letterboxd member's diary entries",
        guild=guild,
    )
    @app_commands.describe(member="The followed member's Letterboxd username")
    async def unfollow(interaction: discord.Interaction, member: UsernameInput) -> None:
        username = normalise_username(member)
        if not await job.is_followed(username):
            await interaction.response.send_message(not_followed_reply(username), ephemeral=True)
            return
        # Waits for any running poll to finish, which can take a while.
        await interaction.response.defer(thinking=True)
        removed = await job.unfollow(username)
        await interaction.followup.send(
            unfollowed_reply(username) if removed else not_followed_reply(username)
        )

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

    @tree.command(
        name="followed-letterboxd-members",
        description="List the Letterboxd members whose diaries are posted here",
        guild=guild,
    )
    async def followed_members(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            followed_members_reply(await job.followed_members()),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @tree.command(
        name="refresh-letterboxd",
        description="Check a followed member's diary now and post anything new",
        guild=guild,
    )
    @app_commands.describe(member="The followed member's Letterboxd username")
    async def refresh(interaction: discord.Interaction, member: UsernameInput) -> None:
        # Fetching can overrun the 3-second window, and may wait on a poll.
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await job.refresh(member, notifier)
        await interaction.followup.send(refresh_reply(outcome), ephemeral=True)

    @tree.command(
        name="letterboxd-user",
        description="Show a Letterboxd member's profile page",
        guild=guild,
    )
    @app_commands.describe(username="Their Letterboxd username, followed or not")
    async def letterboxd_user(interaction: discord.Interaction, username: UsernameInput) -> None:
        link = profile_reply(username)
        if link is None:
            await interaction.response.send_message(INVALID_USERNAME_REPLY, ephemeral=True)
            return
        await interaction.response.send_message(link)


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
