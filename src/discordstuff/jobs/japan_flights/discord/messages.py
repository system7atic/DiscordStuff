"""Discord messages for Japan flight deals: one embed per deal, with the
subscribers' mentions above them. Shares no code with other Jobs' messages."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import discord

from discordstuff.jobs.japan_flights.models import DealPost

EMBED_COLOUR = discord.Color.from_rgb(188, 0, 45)  # the red of Japan's flag
# Discord allows at most 10 embeds per message.
MAX_EMBEDS_PER_MESSAGE = 10
# Discord rejects a whole message with an embed title over 256 characters.
MAX_TITLE_LENGTH = 256
# Enough to show the price and dates RFD posts lead with, short enough that a
# few deals still fit on screen.
MAX_SUMMARY_LENGTH = 300


@dataclass(frozen=True)
class DealMessage:
    deals: tuple[DealPost, ...]
    content: str | None

    def to_send_kwargs(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "embeds": [deal_embed(deal) for deal in self.deals],
            # Only the subscribers' own mentions ping, whatever a post says.
            "allowed_mentions": discord.AllowedMentions(
                everyone=False, roles=False, users=True, replied_user=False
            ),
        }


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def deal_embed(deal: DealPost) -> discord.Embed:
    embed = discord.Embed(
        title=_shorten(discord.utils.escape_markdown(deal.title), MAX_TITLE_LENGTH),
        url=deal.url,
        description=_shorten(discord.utils.escape_markdown(deal.summary), MAX_SUMMARY_LENGTH)
        or None,
        colour=EMBED_COLOUR,
        timestamp=deal.published_at,
    )
    embed.set_author(name=deal.site.display_name)
    return embed


def mentions(subscriber_ids: Sequence[int]) -> str | None:
    return " ".join(f"<@{user_id}>" for user_id in subscriber_ids) or None


def build_deal_messages(
    deals: Sequence[DealPost], subscriber_ids: Sequence[int]
) -> list[DealMessage]:
    """Up to 10 deals a message. The mentions go on the first message only, so
    nobody is pinged twice for one run."""
    content = mentions(subscriber_ids)
    messages: list[DealMessage] = []
    for start in range(0, len(deals), MAX_EMBEDS_PER_MESSAGE):
        chunk = tuple(deals[start : start + MAX_EMBEDS_PER_MESSAGE])
        messages.append(DealMessage(chunk, content if start == 0 else None))
    return messages
