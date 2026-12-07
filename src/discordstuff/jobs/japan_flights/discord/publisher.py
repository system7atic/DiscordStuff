import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from typing import Protocol

import discord

from discordstuff.errors import describe_exception
from discordstuff.jobs.japan_flights.discord.messages import DealMessage, build_deal_messages
from discordstuff.jobs.japan_flights.job import PublishResult
from discordstuff.jobs.japan_flights.models import DealPost
from discordstuff.notifications.discord.client import DiscordClient

logger = logging.getLogger(__name__)

# Discord's answer to a message it will never accept (an invalid form body).
# Anything else, such as a 5xx or a permissions error, can recover.
HTTP_BAD_REQUEST = 400


class JapanFlightSubscriberSource(Protocol):
    async def list_all(self) -> list[int]: ...


class DiscordDealPublisher:
    """Posts Japan flight deals to the shared channel, through the generic
    DiscordClient rather than another Job's notifier."""

    def __init__(
        self,
        discord_client: DiscordClient,
        channel_id: int,
        subscribers: JapanFlightSubscriberSource,
    ):
        self._discord = discord_client
        self._channel_id = channel_id
        self._subscribers = subscribers

    async def publish(self, posts: Sequence[DealPost]) -> AsyncIterator[PublishResult]:
        channel = await self._channel()
        subscriber_ids = await self._subscribers.list_all()
        for message in build_deal_messages(posts, subscriber_ids):
            async for result in self._send(channel, message):
                yield result
        logger.info("Sent %d Japan flight deals to %d subscribers", len(posts), len(subscriber_ids))

    async def _send(
        self, channel: discord.abc.Messageable, message: DealMessage
    ) -> AsyncIterator[PublishResult]:
        """A refused message is retried a deal at a time, so one bad deal
        can't keep the rest from posting."""
        rejection = await _try_send(channel, message)
        if rejection is None or len(message.deals) == 1:
            yield PublishResult(message.deals, rejection)
            return
        content = message.content
        for deal in message.deals:
            single = replace(message, deals=(deal,), content=content)
            single_rejection = await _try_send(channel, single)
            if single_rejection is None:
                content = None
            yield PublishResult(single.deals, single_rejection)

    async def _channel(self) -> discord.abc.Messageable:
        # Repeats the other Jobs' lookup rather than sharing it, so this Job
        # never depends on their code.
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


async def _try_send(channel: discord.abc.Messageable, message: DealMessage) -> str | None:
    """None once sent, or why Discord refused it for good. Raises on any failure
    a later retry could get past."""
    try:
        await channel.send(**message.to_send_kwargs())
    except discord.HTTPException as exc:
        if exc.status != HTTP_BAD_REQUEST:
            raise
        return describe_exception(exc)
    return None
