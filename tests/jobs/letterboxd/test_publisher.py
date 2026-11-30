from types import SimpleNamespace

import discord
import pytest

from discordstuff.jobs.letterboxd.discord.messages import build_activity_messages
from discordstuff.jobs.letterboxd.discord.publisher import post_activity_messages
from discordstuff.jobs.letterboxd.models import Activity
from tests.jobs.letterboxd.fakes import entry


def _http_error(status: int, reason: str) -> discord.HTTPException:
    return discord.HTTPException(SimpleNamespace(status=status, reason=reason), "Invalid Form Body")


class FakeChannel:
    """Records each send. Refuses (400) any message carrying a refused film."""

    def __init__(self, refuse_titles: set[str] = frozenset(), fail_with: Exception | None = None):
        self.sent: list[dict] = []
        self._refuse_titles = refuse_titles
        self._fail_with = fail_with

    async def send(self, **kwargs) -> None:
        if self._fail_with:
            raise self._fail_with
        if any(embed.title.split(" (")[0] in self._refuse_titles for embed in kwargs["embeds"]):
            raise _http_error(400, "Bad Request")
        self.sent.append(kwargs)


def _activities(*titles: str) -> list[Activity]:
    return [Activity("alex", entry(n, film_title=title)) for n, title in enumerate(titles)]


async def _post(channel: FakeChannel, activities: list[Activity]) -> list:
    messages = build_activity_messages(activities, [111])
    return [result async for result in post_activity_messages(channel.send, messages)]


async def test_a_refused_message_is_retried_one_activity_at_a_time():
    channel = FakeChannel(refuse_titles={"Bad"})

    results = await _post(channel, _activities("Good", "Bad", "Fine"))

    assert [(r.activities[0].entry.film_title, r.rejection is None) for r in results] == [
        ("Good", True),
        ("Bad", False),
        ("Fine", True),
    ]
    assert "400 Bad Request" in results[1].rejection
    # The mentions go out once, with the first Activity that posted.
    assert [message.get("content", "") for message in channel.sent] == [
        "<@111> **New Letterboxd activity**",
        "",
    ]


async def test_a_refused_message_of_one_activity_is_not_sent_again():
    channel = FakeChannel(refuse_titles={"Bad"})

    [result] = await _post(channel, _activities("Bad"))

    assert result.rejection is not None
    assert channel.sent == []


@pytest.mark.parametrize("status", [403, 404, 500, 503])
async def test_failures_that_can_recover_raise_so_the_activity_retries(status):
    channel = FakeChannel(fail_with=_http_error(status, "Nope"))

    with pytest.raises(discord.HTTPException):
        await _post(channel, _activities("Good"))
