from unittest.mock import AsyncMock, Mock

import discord
import pytest

from discordstuff.notifications.discord.client import DiscordClient

pytestmark = pytest.mark.unit


def _ready_client() -> DiscordClient:
    discord_client = DiscordClient(guild_id=123)
    discord_client.ready.set()
    return discord_client


async def test_a_cached_channel_is_used_without_fetching() -> None:
    discord_client = _ready_client()
    channel = Mock(spec=discord.TextChannel)
    discord_client.client.get_channel = Mock(return_value=channel)
    discord_client.client.fetch_channel = AsyncMock()

    assert await discord_client.messageable_channel(42) is channel
    discord_client.client.fetch_channel.assert_not_awaited()


async def test_an_uncached_channel_is_fetched() -> None:
    discord_client = _ready_client()
    channel = Mock(spec=discord.TextChannel)
    discord_client.client.get_channel = Mock(return_value=None)
    discord_client.client.fetch_channel = AsyncMock(return_value=channel)

    assert await discord_client.messageable_channel(42) is channel
    discord_client.client.fetch_channel.assert_awaited_once_with(42)


async def test_a_channel_that_cant_receive_messages_is_refused() -> None:
    discord_client = _ready_client()
    discord_client.client.get_channel = Mock(return_value=Mock(spec=discord.CategoryChannel))

    with pytest.raises(TypeError, match="configure a text channel ID"):
        await discord_client.messageable_channel(42)
