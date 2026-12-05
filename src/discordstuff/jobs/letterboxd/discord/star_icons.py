"""The stars on a card. Discord has no half-star emoji, so the bot uploads its
own full and half star as application emojis (owned by the bot itself, usable
in any server it posts to) the first time it needs them, and reuses them after.
The dev and prod bots are separate applications, so each uploads its own."""

import asyncio
import logging
from dataclasses import dataclass
from importlib import resources

import discord

from discordstuff.notifications.discord.client import DiscordClient

logger = logging.getLogger(__name__)

FULL_STAR_EMOJI_NAME = "letterboxd_star"
HALF_STAR_EMOJI_NAME = "letterboxd_half_star"
_IMAGE_FILES = {FULL_STAR_EMOJI_NAME: "star.png", HALF_STAR_EMOJI_NAME: "half_star.png"}
_IMAGE_PACKAGE = "discordstuff.jobs.letterboxd.discord"


@dataclass(frozen=True)
class StarIcons:
    """How a card writes a full and a half star."""

    full: str = "⭐"
    half: str = "½"


# Used if the bot's own emojis can't be found or uploaded, so cards still post.
FALLBACK_STAR_ICONS = StarIcons()


def _image(name: str) -> bytes:
    return resources.files(_IMAGE_PACKAGE).joinpath("emoji", _IMAGE_FILES[name]).read_bytes()


class StarIconSource:
    """Looks the bot's star emojis up, uploading any that are missing, once.
    A failure is logged and answered with FALLBACK_STAR_ICONS, and the next
    call tries again."""

    def __init__(self, discord_client: DiscordClient):
        self._discord = discord_client
        self._icons: StarIcons | None = None
        # So two cards posting at once can't both upload the same emoji.
        self._lock = asyncio.Lock()

    async def get(self) -> StarIcons:
        async with self._lock:
            if self._icons is None:
                self._icons = await self._load()
            return self._icons or FALLBACK_STAR_ICONS

    async def _load(self) -> StarIcons | None:
        try:
            await self._discord.wait_until_ready()
            client = self._discord.client
            existing = {emoji.name: emoji for emoji in await client.fetch_application_emojis()}
            emojis = {
                name: existing.get(name) or await self._upload(client, name)
                for name in _IMAGE_FILES
            }
        except Exception:
            # Any failure, not just Discord's: stars are decoration, and the
            # cards must still post (spec section 5).
            logger.exception("Couldn't set up the star emojis, cards will use ⭐ and ½")
            return None
        return StarIcons(
            full=str(emojis[FULL_STAR_EMOJI_NAME]), half=str(emojis[HALF_STAR_EMOJI_NAME])
        )

    async def _upload(self, client: discord.Client, name: str) -> discord.Emoji:
        emoji = await client.create_application_emoji(name=name, image=_image(name))
        logger.info("Uploaded the %s emoji to the bot", name)
        return emoji
