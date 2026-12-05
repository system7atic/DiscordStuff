import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Collection, Sequence
from dataclasses import replace
from typing import Any, Protocol

import discord

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.discord.messages import ActivityMessage, build_activity_messages
from discordstuff.jobs.letterboxd.discord.star_icons import StarIcons
from discordstuff.jobs.letterboxd.models import Activity, PostResult
from discordstuff.notifications.discord.client import DiscordClient

logger = logging.getLogger(__name__)

# Discord's answer to a message it will never accept as sent (an invalid form
# body). Anything else, such as a 5xx or a permissions error, can recover.
HTTP_BAD_REQUEST = 400
# The most posting waits on server nicknames before falling back to Letterboxd
# names, since it runs while the job holds its lock.
NAME_LOOKUP_DEADLINE_SECONDS = 10

SendMessage = Callable[..., Awaitable[Any]]


class LetterboxdSubscriberSource(Protocol):
    async def list_all(self) -> list[int]: ...


class StarIconProvider(Protocol):
    async def get(self) -> StarIcons: ...


class DisplayNameSource(Protocol):
    async def lookup(self, user_ids: Collection[int]) -> dict[int, str]:
        """User ID to server display name, leaving out anyone not found."""
        ...


async def _lookup_names(display_names: DisplayNameSource, user_ids: set[int]) -> dict[int, str]:
    """Best effort, so a slow or broken lookup never costs a post: on a timeout
    or any error, every card uses the Letterboxd name."""
    if not user_ids:
        return {}
    try:
        return await asyncio.wait_for(display_names.lookup(user_ids), NAME_LOOKUP_DEADLINE_SECONDS)
    except TimeoutError:
        logger.warning(
            "Server nicknames took over %ds, posting with Letterboxd names",
            NAME_LOOKUP_DEADLINE_SECONDS,
        )
    except Exception:
        logger.exception("Server nickname lookup failed, posting with Letterboxd names")
    return {}


async def with_discord_names(
    activities: Sequence[Activity], display_names: DisplayNameSource
) -> list[Activity]:
    """Each Activity with its linked Discord user's server nickname, for the
    card's author line."""
    user_ids = {a.discord_user_id for a in activities if a.discord_user_id is not None}
    names = await _lookup_names(display_names, user_ids)
    return [
        (
            replace(activity, discord_name=names.get(activity.discord_user_id))
            if activity.discord_user_id is not None
            else activity
        )
        for activity in activities
    ]


async def _try_send(send: SendMessage, message: ActivityMessage) -> str | None:
    """None once posted, or why Discord refused it for good. Raises on any
    failure that a later retry could get past."""
    try:
        await send(**message.to_send_kwargs())
    except discord.HTTPException as exc:
        if exc.status != HTTP_BAD_REQUEST:
            raise
        return describe_exception(exc)
    return None


async def _post_one_at_a_time(
    send: SendMessage, message: ActivityMessage
) -> AsyncIterator[PostResult]:
    """Narrows a refused message down to the Activity Discord won't take, so
    the rest still post. The mentions go with the first one that posts."""
    content = message.content
    for activity in message.activities:
        single = replace(message, activities=(activity,), content=content)
        rejection = await _try_send(send, single)
        if rejection is None:
            content = None
        yield PostResult(single.activities, rejection)


async def post_activity_messages(
    send: SendMessage, messages: Sequence[ActivityMessage]
) -> AsyncIterator[PostResult]:
    """Posts each message in turn, yielding its Activity once it's done with so
    it can be recorded straight away."""
    for message in messages:
        rejection = await _try_send(send, message)
        if rejection is None or len(message.activities) == 1:
            yield PostResult(message.activities, rejection)
            continue
        logger.warning(
            "Discord refused a message of %d Letterboxd Activity (%s), posting them one at a time",
            len(message.activities),
            rejection,
        )
        async for result in _post_one_at_a_time(send, message):
            yield result


class DiscordActivityPublisher:
    """Posts Letterboxd messages to the shared channel, through the generic
    DiscordClient rather than the Cineplex notifier."""

    def __init__(
        self,
        discord_client: DiscordClient,
        channel_id: int,
        letterboxd_subscribers: LetterboxdSubscriberSource,
        star_icons: StarIconProvider,
        display_names: DisplayNameSource,
    ):
        self._discord = discord_client
        self._channel_id = channel_id
        self._letterboxd_subscribers = letterboxd_subscribers
        self._star_icons = star_icons
        self._display_names = display_names

    async def publish(self, activities: Sequence[Activity]) -> AsyncGenerator[PostResult, None]:
        channel = await self._channel()
        subscriber_ids = await self._letterboxd_subscribers.list_all()
        icons = await self._star_icons.get()
        named = await with_discord_names(activities, self._display_names)
        messages = build_activity_messages(named, subscriber_ids, icons)
        async for result in post_activity_messages(channel.send, messages):
            yield result
        logger.info(
            "Finished sending %d Letterboxd Activity in %d messages to %d Letterboxd subscribers",
            len(activities),
            len(messages),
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
