import logging
from collections.abc import Sequence
from typing import Protocol

import discord

from discordstuff.jobs.letterboxd.discord.messages import build_activity_messages
from discordstuff.jobs.letterboxd.models import Activity
from discordstuff.notifications.discord.client import DiscordClient

logger = logging.getLogger(__name__)


class LetterboxdSubscriberSource(Protocol):
    async def list_all(self) -> list[int]: ...


class DiscordActivityPublisher:
    """Posts Letterboxd messages to the shared channel, through the generic
    DiscordClient rather than the Cineplex notifier."""

    def __init__(
        self,
        discord_client: DiscordClient,
        channel_id: int,
        letterboxd_subscribers: LetterboxdSubscriberSource,
    ):
        self._discord = discord_client
        self._channel_id = channel_id
        self._letterboxd_subscribers = letterboxd_subscribers

    async def publish(self, activities: Sequence[Activity]) -> None:
        """Raises if any message fails, so the Job records nothing and retries.
        A failure after the mentions went out can repeat them next cycle, which
        is preferred over a lost alert."""
        channel = await self._channel()
        subscriber_ids = await self._letterboxd_subscribers.list_all()
        for message in build_activity_messages(activities, subscriber_ids):
            await channel.send(**message)
        logger.info(
            "Posted %d Letterboxd Activity to %d Letterboxd subscribers",
            len(activities),
            len(subscriber_ids),
        )

    async def announce(self, content: str) -> None:
        """A plain channel message, such as a follow confirmation. Mentions
        nobody, whatever the text contains."""
        channel = await self._channel()
        await channel.send(content=content, allowed_mentions=discord.AllowedMentions.none())

    async def _channel(self) -> discord.abc.Messageable:
        # Deliberately repeats the Cineplex notifier's lookup instead of
        # sharing it, so this job never depends on Cineplex code.
        await self._discord.wait_until_ready()
        client = self._discord.client
        channel = client.get_channel(self._channel_id) or await client.fetch_channel(
            self._channel_id
        )
        if not isinstance(channel, discord.abc.Messageable):
            raise TypeError(
                f"Discord channel {self._channel_id} is a {type(channel).__name__}, which can't "
                "receive messages - configure a text channel ID instead."
            )
        return channel
