import asyncio
from collections.abc import Collection
from types import SimpleNamespace

import discord
import pytest

from discordstuff.jobs.letterboxd.discord import publisher
from discordstuff.jobs.letterboxd.discord.display_names import GuildDisplayNames
from discordstuff.jobs.letterboxd.discord.publisher import with_discord_names
from discordstuff.jobs.letterboxd.models import Activity
from tests.jobs.letterboxd.fakes import entry

CACHED, FETCHED, LEFT, BROKEN, DISCONNECTED = 1, 2, 3, 4, 5


def _http_error(status: int) -> discord.HTTPException:
    response = SimpleNamespace(status=status, reason="Nope")
    if status == 404:
        return discord.NotFound(response, "Unknown Member")
    return discord.HTTPException(response, "Server error")


class FakeGuild:
    """One member in the cache, one only fetchable, one who left the server,
    one whose lookup Discord fails, and one whose connection drops."""

    def __init__(self) -> None:
        self.fetched: list[int] = []

    def get_member(self, user_id: int) -> SimpleNamespace | None:
        return SimpleNamespace(display_name="Cached Nick") if user_id == CACHED else None

    async def fetch_member(self, user_id: int) -> SimpleNamespace:
        self.fetched.append(user_id)
        if user_id == LEFT:
            raise _http_error(404)
        if user_id == BROKEN:
            raise _http_error(500)
        if user_id == DISCONNECTED:
            raise ConnectionResetError("connection reset by peer")
        return SimpleNamespace(display_name="Fetched Nick")


def _discord_client(
    guild: FakeGuild | None, fetch_guild_error: Exception | None = None
) -> SimpleNamespace:
    async def fetch_guild(_guild_id: int) -> FakeGuild | None:
        if fetch_guild_error:
            raise fetch_guild_error
        return guild

    async def wait_until_ready() -> None:
        return None

    return SimpleNamespace(
        client=SimpleNamespace(get_guild=lambda _id: guild, fetch_guild=fetch_guild),
        guild=discord.Object(id=99),
        wait_until_ready=wait_until_ready,
    )


async def test_nicknames_come_from_the_cache_or_a_fetch_and_failed_lookups_are_left_out():
    guild = FakeGuild()
    lookup = GuildDisplayNames(_discord_client(guild))

    names = await lookup.lookup([CACHED, FETCHED, LEFT, BROKEN, DISCONNECTED])

    assert names == {CACHED: "Cached Nick", FETCHED: "Fetched Nick"}
    assert sorted(guild.fetched) == [FETCHED, LEFT, BROKEN, DISCONNECTED]


@pytest.mark.parametrize(
    "error", [_http_error(500), TimeoutError()], ids=["discord error", "network error"]
)
async def test_a_guild_that_cannot_be_fetched_gives_no_names_rather_than_failing(error):
    client = _discord_client(None, fetch_guild_error=error)

    assert await GuildDisplayNames(client).lookup([CACHED]) == {}


class FixedNames:
    def __init__(self, names: dict[int, str]) -> None:
        self.names = names
        self.asked: list[set[int]] = []

    async def lookup(self, user_ids: Collection[int]) -> dict[int, str]:
        self.asked.append(set(user_ids))
        return {uid: name for uid, name in self.names.items() if uid in user_ids}


async def test_each_activity_gets_its_linked_users_nickname_looked_up_once():
    names = FixedNames({1: "Ally"})
    activities = [
        Activity("alex", entry(1), discord_user_id=1),
        Activity("alex", entry(2), discord_user_id=1),
        Activity("sam", entry(3), discord_user_id=2),
        Activity("sample", entry(4)),
    ]

    named = await with_discord_names(activities, names)

    assert [a.discord_name for a in named] == ["Ally", "Ally", None, None]
    assert [a.author_name for a in named] == ["Ally", "Ally", "Alex Example", "Alex Example"]
    assert names.asked == [{1, 2}]


class BrokenNames:
    async def lookup(self, user_ids: Collection[int]) -> dict[int, str]:
        raise RuntimeError("something unexpected")


class SlowNames:
    async def lookup(self, user_ids: Collection[int]) -> dict[int, str]:
        await asyncio.sleep(1)
        return {1: "Too Late"}


@pytest.mark.parametrize("names", [BrokenNames(), SlowNames()], ids=["raises", "too slow"])
async def test_a_failed_or_slow_lookup_falls_back_to_letterboxd_names(names, monkeypatch):
    monkeypatch.setattr(publisher, "NAME_LOOKUP_DEADLINE_SECONDS", 0.01)

    [activity] = await with_discord_names([Activity("alex", entry(1), discord_user_id=1)], names)

    assert activity.author_name == "Alex Example"


async def test_activity_with_no_linked_users_asks_for_no_names():
    names = FixedNames({})

    await with_discord_names([Activity("sample", entry(1))], names)

    assert names.asked == []
