"""Discord messages for Letterboxd Activity: one classic embed per Activity.
Shares no code with the Cineplex messages, so the two jobs stay decoupled."""

from collections.abc import Sequence
from datetime import date

import discord

from discordstuff.jobs.letterboxd.models import Activity

EMBED_COLOUR = discord.Color.from_rgb(0, 224, 84)  # Letterboxd green
HEADER = "**New Letterboxd activity**"
# Discord allows at most 10 embeds per message.
MAX_EMBEDS_PER_MESSAGE = 10

_FULL_STAR, _HALF_STAR = "★", "½"


def _stars(rating: float) -> str:
    whole = int(rating)
    return _FULL_STAR * whole + (_HALF_STAR if rating - whole >= 0.5 else "")


def _format_date(day: date) -> str:
    return f"{day.day} {day:%b} {day.year}"


def _title(activity: Activity) -> str:
    entry = activity.entry
    film = discord.utils.escape_markdown(entry.film_title)
    return f"{film} ({entry.film_year})" if entry.film_year is not None else film


def _description(activity: Activity) -> str:
    watched = activity.entry.watched_date
    kind = activity.kind.value
    return f"{kind} · {_format_date(watched)}" if watched else kind


def build_activity_embed(activity: Activity) -> discord.Embed:
    """The member as author, the film linked as the title, the kind and watched
    date, the poster as a thumbnail, and the stars at the bottom."""
    entry = activity.entry
    embed = discord.Embed(
        title=_title(activity),
        url=entry.link,
        description=_description(activity),
        colour=EMBED_COLOUR,
    )
    # Author names don't render markdown, so they're not escaped.
    embed.set_author(name=entry.member_name)
    if entry.poster_url:
        embed.set_thumbnail(url=entry.poster_url)
    if entry.rating:
        embed.set_footer(text=_stars(entry.rating))
    return embed


def _in_posting_order(activities: Sequence[Activity]) -> list[Activity]:
    """Members alphabetically by display name, each member's Activity oldest first."""
    return sorted(
        activities,
        key=lambda a: (a.entry.member_name.casefold(), a.username, a.entry.published_at),
    )


def build_activity_messages(
    activities: Sequence[Activity], letterboxd_subscriber_ids: Sequence[int]
) -> list[dict]:
    """One embed per Activity, up to 10 per message. The mentions and header go
    in the first message's content, and are left out when there are no
    Letterboxd subscribers; the embeds still post."""
    embeds = [build_activity_embed(activity) for activity in _in_posting_order(activities)]
    messages: list[dict] = [
        {"embeds": embeds[start : start + MAX_EMBEDS_PER_MESSAGE]}
        for start in range(0, len(embeds), MAX_EMBEDS_PER_MESSAGE)
    ]
    if messages and letterboxd_subscriber_ids:
        mentions = " ".join(f"<@{user_id}>" for user_id in letterboxd_subscriber_ids)
        messages[0] = {"content": f"{mentions} {HEADER}", **messages[0]}
    return messages
