import logging
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from typing import Protocol

import discord

from discordstuff.errors import describe_exception
from discordstuff.jobs.japan_flights.discord.messages import DealMessage, chunk_deals, mentions
from discordstuff.jobs.japan_flights.models import DealPost, PublishResult
from discordstuff.notifications.discord.client import DiscordClient

logger = logging.getLogger(__name__)

# Discord's answer to a message it will never accept (an invalid form body).
# Anything else, such as a 5xx or a permissions error, can recover.
HTTP_BAD_REQUEST = 400


class MessageSender(Protocol):
    """Sends one message: a channel's `send`."""

    async def __call__(
        self,
        *,
        content: str | None,
        embeds: list[discord.Embed],
        allowed_mentions: discord.AllowedMentions,
    ) -> object: ...


class JapanFlightSubscriberSource(Protocol):
    async def list_all(self) -> list[int]: ...


class DiscordDealPublisher:
    """Posts Japan flight deals to the shared channel, through the generic
    DiscordClient rather than another Job's notifier."""

    def __init__(
        self,
        discord_client: DiscordClient,
        channel_id: int,
        japan_flight_subscribers: JapanFlightSubscriberSource,
    ) -> None:
        self._discord = discord_client
        self._channel_id = channel_id
        self._japan_flight_subscribers = japan_flight_subscribers

    async def publish(self, deals: Sequence[DealPost]) -> AsyncGenerator[PublishResult, None]:
        channel = await self._channel()
        subscriber_ids = await self._japan_flight_subscribers.list_all()
        logger.info(
            "Posting %d Japan flight deals, mentioning %d Japan flight subscribers",
            len(deals),
            len(subscriber_ids),
        )
        async for result in post_deals(channel.send, deals, subscriber_ids):
            yield result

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


async def post_deals(
    send: MessageSender, deals: Sequence[DealPost], subscriber_ids: Sequence[int]
) -> AsyncIterator[PublishResult]:
    """Posts the deals up to 10 a message. The mentions go on the first message
    Discord accepts, so a refused one never costs Japan flight subscribers their
    ping, and nobody is pinged twice."""
    pending_mentions = mentions(subscriber_ids)
    for chunk in chunk_deals(deals):
        async for result in _send_or_split(send, DealMessage(chunk, pending_mentions)):
            if result.rejection is None:
                pending_mentions = None
            yield result


async def _send_or_split(send: MessageSender, message: DealMessage) -> AsyncIterator[PublishResult]:
    """A refused message is retried a deal at a time, so one bad deal can't keep
    the rest from posting. The mentions go with the first one that posts."""
    rejection = await _try_send(send, message)
    if rejection is None or len(message.deals) == 1:
        yield PublishResult(message.deals, rejection)
        return
    content = message.content
    for deal in message.deals:
        single_rejection = await _try_send(send, DealMessage((deal,), content))
        if single_rejection is None:
            content = None
        yield PublishResult((deal,), single_rejection)


async def _try_send(send: MessageSender, message: DealMessage) -> str | None:
    """None once sent, or why Discord refused it for good. Raises on any failure
    a later retry could get past."""
    try:
        await send(**message.to_send_kwargs())
    except discord.HTTPException as exc:
        if exc.status != HTTP_BAD_REQUEST:
            raise
        return describe_exception(exc)
    return None
