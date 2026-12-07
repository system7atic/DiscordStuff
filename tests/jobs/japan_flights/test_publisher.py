from types import SimpleNamespace
from typing import Any

import discord
import pytest

from discordstuff.jobs.japan_flights.discord.publisher import post_deals
from discordstuff.jobs.japan_flights.job import PublishResult
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from tests.jobs.japan_flights.fixtures import post

pytestmark = pytest.mark.unit


def _http_error(status: int) -> discord.HTTPException:
    return discord.HTTPException(SimpleNamespace(status=status, reason="Bad"), "Invalid Form Body")


class FakeChannel:
    """Records each send. Refuses (400) any message carrying a refused post ID."""

    def __init__(
        self, refuse: frozenset[str] = frozenset(), fail_with: Exception | None = None
    ) -> None:
        self.sent: list[dict[str, Any]] = []
        self._refuse = refuse
        self._fail_with = fail_with

    async def send(self, **kwargs: Any) -> None:
        if self._fail_with:
            raise self._fail_with
        if any(embed.url.rsplit("/", 1)[-1] in self._refuse for embed in kwargs["embeds"]):
            raise _http_error(400)
        self.sent.append(kwargs)


def _deals(count: int) -> list[DealPost]:
    return [post(DealSite.RFD, str(n)) for n in range(count)]


async def _post(channel: FakeChannel, deals: list[DealPost]) -> list[PublishResult]:
    return [result async for result in post_deals(channel.send, deals, [111])]


async def test_subscribers_are_mentioned_once_above_the_first_message() -> None:
    channel = FakeChannel()

    await _post(channel, _deals(12))

    assert [message["content"] for message in channel.sent] == ["<@111>", None]
    assert [len(message["embeds"]) for message in channel.sent] == [10, 2]


async def test_a_refused_message_is_retried_one_deal_at_a_time() -> None:
    channel = FakeChannel(refuse=frozenset({"1"}))

    results = await _post(channel, _deals(3))

    assert [(r.deals[0].post_id, r.rejection is None) for r in results] == [
        ("0", True),
        ("1", False),
        ("2", True),
    ]
    assert [message["content"] for message in channel.sent] == ["<@111>", None]


async def test_the_mentions_move_on_when_the_whole_first_message_is_refused() -> None:
    channel = FakeChannel(refuse=frozenset(str(n) for n in range(10)))

    results = await _post(channel, _deals(11))

    assert sum(result.rejection is None for result in results) == 1
    [message] = channel.sent
    assert message["content"] == "<@111>"


async def test_a_failure_discord_might_recover_from_is_raised() -> None:
    channel = FakeChannel(fail_with=_http_error(503))

    with pytest.raises(discord.HTTPException):
        await _post(channel, _deals(1))
