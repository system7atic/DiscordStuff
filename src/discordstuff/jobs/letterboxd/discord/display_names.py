"""Server nicknames of the Discord users Followed members are linked to, for
the card's author line. Best effort: a card falls back to the Letterboxd
display name, so a failed lookup never costs a post."""

import asyncio
import logging
from collections.abc import Collection

import discord

from discordstuff.notifications.discord.client import DiscordClient

logger = logging.getLogger(__name__)


class GuildDisplayNames:
    """Looks each user up in the configured guild. Members aren't cached (the
    bot doesn't have the members intent), so each lookup is one API call; they
    run concurrently."""

    def __init__(self, discord_client: DiscordClient):
        self._discord = discord_client

    async def lookup(self, user_ids: Collection[int]) -> dict[int, str]:
        """User ID to server display name, leaving out anyone not found or whose
        lookup failed. Never raises: any error just costs that name."""
        if not user_ids:
            return {}
        try:
            guild = await self._guild()
        except Exception:
            logger.warning(
                "Couldn't fetch Discord guild %s, using Letterboxd names on cards",
                self._discord.guild.id,
                exc_info=True,
            )
            return {}
        ordered = list(user_ids)
        names = await asyncio.gather(*(self._display_name(guild, uid) for uid in ordered))
        return {uid: name for uid, name in zip(ordered, names, strict=True) if name is not None}

    async def _guild(self) -> discord.Guild:
        await self._discord.wait_until_ready()
        guild_id = self._discord.guild.id
        client = self._discord.client
        return client.get_guild(guild_id) or await client.fetch_guild(guild_id)

    async def _display_name(self, guild: discord.Guild, user_id: int) -> str | None:
        member = guild.get_member(user_id)
        if member is not None:
            return member.display_name
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            logger.info(
                "Discord user %s isn't in the server any more, using their Letterboxd name",
                user_id,
            )
            return None
        except Exception:
            logger.warning(
                "Couldn't look up Discord user %s, using their Letterboxd name",
                user_id,
                exc_info=True,
            )
            return None
        return member.display_name
