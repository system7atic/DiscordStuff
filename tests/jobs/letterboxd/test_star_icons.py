from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any

import discord

from discordstuff.jobs.letterboxd.discord.messages import build_activity_messages
from discordstuff.jobs.letterboxd.discord.publisher import post_activity_messages
from discordstuff.jobs.letterboxd.discord.star_icons import (
    FALLBACK_STAR_ICONS,
    StarIcons,
    StarIconSource,
)
from discordstuff.jobs.letterboxd.models import Activity
from tests.jobs.letterboxd.fakes import entry

PNG_SIGNATURE = b"\x89PNG"


@dataclass(frozen=True)
class FakeEmoji:
    name: str
    id: int

    def __str__(self) -> str:
        return f"<:{self.name}:{self.id}>"


@dataclass
class FakeEmojiClient:
    existing: list[FakeEmoji] = field(default_factory=list)
    fail_with: Exception | None = None
    uploads: list[tuple[str, bytes]] = field(default_factory=list)
    fetches: int = 0

    async def fetch_application_emojis(self) -> list[FakeEmoji]:
        self.fetches += 1
        if self.fail_with:
            raise self.fail_with
        return list(self.existing)

    async def create_application_emoji(self, *, name: str, image: bytes) -> FakeEmoji:
        self.uploads.append((name, image))
        return FakeEmoji(name, 900 + len(self.uploads))


class FakeDiscord:
    def __init__(self, client: FakeEmojiClient):
        self.client = client

    async def wait_until_ready(self) -> None:
        return None


def _http_error(status: int) -> discord.HTTPException:
    return discord.HTTPException(SimpleNamespace(status=status, reason="Nope"), "Nope")


async def test_emojis_the_bot_already_has_are_reused_without_uploading():
    client = FakeEmojiClient(
        existing=[FakeEmoji("letterboxd_star", 1), FakeEmoji("letterboxd_half_star", 2)]
    )

    icons = await StarIconSource(FakeDiscord(client)).get()

    assert icons == StarIcons(full="<:letterboxd_star:1>", half="<:letterboxd_half_star:2>")
    assert client.uploads == []


async def test_missing_emojis_are_uploaded_from_the_bundled_images_once():
    client = FakeEmojiClient(existing=[FakeEmoji("letterboxd_star", 1)])
    source = StarIconSource(FakeDiscord(client))

    first = await source.get()
    second = await source.get()

    assert (
        first
        == second
        == StarIcons(full="<:letterboxd_star:1>", half="<:letterboxd_half_star:901>")
    )
    [(name, image)] = client.uploads
    assert name == "letterboxd_half_star"
    assert image.startswith(PNG_SIGNATURE)
    assert client.fetches == 1


async def test_a_discord_failure_falls_back_to_plain_stars_and_tries_again_next_time():
    client = FakeEmojiClient(fail_with=_http_error(500))
    source = StarIconSource(FakeDiscord(client))

    assert await source.get() == FALLBACK_STAR_ICONS
    client.fail_with = None
    client.existing = [FakeEmoji("letterboxd_star", 1), FakeEmoji("letterboxd_half_star", 2)]

    assert (await source.get()).half == "<:letterboxd_half_star:2>"
    assert client.fetches == 2


async def test_any_other_failure_also_falls_back_so_the_cards_still_post():
    client = FakeEmojiClient(fail_with=discord.ClientException("no application ID"))

    assert await StarIconSource(FakeDiscord(client)).get() == FALLBACK_STAR_ICONS


ICONS = StarIcons(full="<:s:1>", half="<:h:2>")


def test_cards_write_the_rating_with_the_given_icons():
    activity = Activity("alex", replace(entry(1), rating=3.5))

    [message] = build_activity_messages([activity], [], ICONS)
    [embed] = message.to_send_kwargs()["embeds"]

    assert embed.description == "<:s:1><:s:1><:s:1><:h:2>"


async def test_a_message_retried_one_card_at_a_time_keeps_its_icons():
    sent: list[dict] = []

    async def send(**kwargs: Any) -> None:
        if len(kwargs["embeds"]) > 1:
            raise _http_error(400)
        sent.append(kwargs)

    activities = [Activity("alex", replace(entry(n), rating=1.0)) for n in range(2)]
    messages = build_activity_messages(activities, [], ICONS)

    _ = [result async for result in post_activity_messages(send, messages)]

    assert [message["embeds"][0].description for message in sent] == ["<:s:1>", "<:s:1>"]
