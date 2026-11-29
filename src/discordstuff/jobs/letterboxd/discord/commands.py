"""Slash commands for the Letterboxd job. Registered only when `letterboxd` is
an Enabled job, and independent of the Cineplex commands."""

import logging
from typing import Protocol

import discord
from discord import app_commands

from discordstuff.jobs.letterboxd.discord.messages import build_activity_messages
from discordstuff.jobs.letterboxd.discord.publisher import DiscordActivityPublisher
from discordstuff.jobs.letterboxd.discord.replies import (
    follow_announcement,
    follow_reply,
    followed_members_reply,
    not_followed_reply,
    refresh_reply,
    unfollowed_reply,
)
from discordstuff.jobs.letterboxd.discord.samples import sample_activities
from discordstuff.jobs.letterboxd.job import LetterboxdJob, normalise_username
from discordstuff.jobs.letterboxd.outcomes import FollowStatus
from discordstuff.notifications.base import Notifier

logger = logging.getLogger(__name__)

# Discord's cap on autocomplete suggestions.
MAX_AUTOCOMPLETE_CHOICES = 25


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
    async def followed_member_choices(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        typed = current.strip().lower()
        members = await job.followed_members()
        return [
            app_commands.Choice(name=member.username, value=member.username)
            for member in members
            if typed in member.username
        ][:MAX_AUTOCOMPLETE_CHOICES]

    @tree.command(
        name="follow-letterboxd-member",
        description="Post a Letterboxd member's new diary entries in this server",
        guild=guild,
    )
    @app_commands.describe(username="Their Letterboxd username, as in letterboxd.com/<username>")
    async def follow(interaction: discord.Interaction, username: str) -> None:
        # Fetching the feed can overrun Discord's 3-second reply window.
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await job.follow(username)
        if outcome.status is FollowStatus.FOLLOWED:
            await publisher.announce(follow_announcement(outcome))
        await interaction.followup.send(follow_reply(outcome), ephemeral=True)

    @tree.command(
        name="unfollow-letterboxd-member",
        description="Stop posting a Letterboxd member's diary entries",
        guild=guild,
    )
    @app_commands.describe(member="The followed member to stop posting")
    @app_commands.autocomplete(member=followed_member_choices)
    async def unfollow(interaction: discord.Interaction, member: str) -> None:
        username = normalise_username(member)
        followed = {m.username for m in await job.followed_members()}
        if username not in followed:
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
    @app_commands.describe(member="The followed member to check")
    @app_commands.autocomplete(member=followed_member_choices)
    async def refresh(interaction: discord.Interaction, member: str) -> None:
        # Fetching can overrun the 3-second window, and may wait on a poll.
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await job.refresh(member, notifier)
        await interaction.followup.send(refresh_reply(outcome), ephemeral=True)


def register_letterboxd_test_command(tree: app_commands.CommandTree, guild: discord.Object) -> None:
    @tree.command(
        name="test-letterboxd",
        description="Preview the Letterboxd activity card layout with fabricated sample data",
        guild=guild,
    )
    async def test_letterboxd(interaction: discord.Interaction) -> None:
        messages = build_activity_messages(sample_activities(), [interaction.user.id])
        await interaction.response.send_message(**messages[0], ephemeral=True)
        for message in messages[1:]:
            await interaction.followup.send(**message, ephemeral=True)
