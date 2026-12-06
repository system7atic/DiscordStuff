"""Discord messages for Letterboxd Activity: one classic embed per Activity.
Shares no code with the Cineplex messages, so the two jobs stay decoupled."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import discord

from discordstuff.jobs.letterboxd.client import PROFILE_URL
from discordstuff.jobs.letterboxd.discord.star_icons import FALLBACK_STAR_ICONS, StarIcons
from discordstuff.jobs.letterboxd.models import Activity, FilmRatings, SecondOpinion

EMBED_COLOUR = discord.Color.from_rgb(0, 224, 84)  # Letterboxd green
# Discord allows at most 10 embeds per message.
MAX_EMBEDS_PER_MESSAGE = 10
# Discord's limits on an embed's title and author name. Over them, it rejects
# the whole message, so they're shortened instead.
MAX_TITLE_LENGTH = 256
MAX_AUTHOR_LENGTH = 256
# Beside the stars when the member liked the film in the entry. Orange, like
# Letterboxd's own like heart.
LIKE_HEART = "🧡"


def _stars(rating: float, icons: StarIcons) -> str:
    whole = int(rating)
    return icons.full * whole + (icons.half if rating - whole >= 0.5 else "")


def _rating_line(rating: float | None, liked: bool, icons: StarIcons) -> str | None:
    """The stars, then the heart if it was liked: just the heart when unrated."""
    parts = [_stars(rating, icons) if rating else None, LIKE_HEART if liked else None]
    line = " ".join(part for part in parts if part is not None)
    return line or None


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _format_date(day: date) -> str:
    """e.g. "Dec 1 2026"."""
    return f"{day:%b} {day.day} {day.year}"


def _title(activity: Activity) -> str:
    entry = activity.entry
    film = discord.utils.escape_markdown(entry.film_title)
    title = f"{film} ({entry.film_year})" if entry.film_year is not None else film
    return _shorten(title, MAX_TITLE_LENGTH)


def _author(activity: Activity) -> str:
    """e.g. "Alex watched", using the linked Discord user's server nickname when
    known. Author names don't render markdown, so the name isn't escaped."""
    return _shorten(f"{activity.author_name} {activity.kind.value.lower()}", MAX_AUTHOR_LENGTH)


def _description(activity: Activity, icons: StarIcons) -> str | None:
    """The watched date, a blank line, and the stars and like heart, then any
    second opinion's remark. Either line is left out when the entry doesn't
    have it."""
    entry = activity.entry
    lines = [
        _format_date(entry.watched_date) if entry.watched_date else None,
        _rating_line(entry.rating, entry.liked, icons),
    ]
    details = "\n\n".join(line for line in lines if line is not None)
    if activity.second_opinion:
        remark = f"*{activity.second_opinion.remark}*"
        return f"{details}\n\n{remark}" if details else remark
    return details or None


def _imdb_line(ratings: FilmRatings) -> str | None:
    """Linked to the film's IMDb page when its ID is known, so it's there to
    click even when OMDb has no score (or no key is configured)."""
    label = f"IMDb {ratings.imdb:.1f}/10" if ratings.imdb is not None else "IMDb"
    if ratings.imdb_url:
        return f"[{label}]({ratings.imdb_url})"
    return label if ratings.imdb is not None else None


def _site_lines(ratings: FilmRatings) -> list[str]:
    lines = [
        f"Letterboxd {ratings.letterboxd:.1f}/5" if ratings.letterboxd is not None else None,
        _imdb_line(ratings),
        (
            f"Rotten Tomatoes {ratings.rotten_tomatoes}%"
            if ratings.rotten_tomatoes is not None
            else None
        ),
        f"Metacritic {ratings.metacritic}/100" if ratings.metacritic is not None else None,
    ]
    return [line for line in lines if line is not None]


def _add_second_opinion(embed: discord.Embed, opinion: SecondOpinion) -> None:
    """What everyone else thought, as a field: each site's own score on its own
    line, with IMDb linked."""
    lines = _site_lines(opinion.ratings)
    embed.add_field(
        name="Everyone else",
        value="\n".join(lines) if lines else "Nobody else has rated it yet.",
        inline=False,
    )


def build_activity_embed(
    activity: Activity, icons: StarIcons = FALLBACK_STAR_ICONS
) -> discord.Embed:
    """One line each, top to bottom: who did what ("Alex watched"), the film
    linked as the title, the watched date, and the stars (with a heart if
    liked). The poster is the thumbnail."""
    entry = activity.entry
    embed = discord.Embed(
        title=_title(activity),
        url=entry.link,
        description=_description(activity, icons),
        colour=EMBED_COLOUR,
    )
    # Followed usernames are validated as letters, digits and underscores, so
    # the profile link is always a plain URL Discord accepts.
    embed.set_author(name=_author(activity), url=PROFILE_URL.format(username=activity.username))
    if entry.poster_url:
        embed.set_thumbnail(url=entry.poster_url)
    if activity.second_opinion:
        _add_second_opinion(embed, activity.second_opinion)
    return embed


def _in_posting_order(activities: Sequence[Activity]) -> list[Activity]:
    """Members alphabetically by the name on their cards, each member's Activity
    oldest first."""
    return sorted(
        activities,
        key=lambda a: (a.author_name.casefold(), a.username, a.entry.published_at),
    )


@dataclass(frozen=True)
class ActivityMessage:
    """One channel message and the Activity it carries, so each Activity can be
    recorded as soon as its own message is posted."""

    activities: tuple[Activity, ...]
    content: str | None = None
    icons: StarIcons = FALLBACK_STAR_ICONS

    def to_send_kwargs(self) -> dict[str, Any]:
        """Fresh embeds on every call, since discord.Embed is mutable."""
        kwargs: dict[str, Any] = {
            "embeds": [build_activity_embed(a, self.icons) for a in self.activities]
        }
        if self.content:
            kwargs["content"] = self.content
        return kwargs


def build_activity_messages(
    activities: Sequence[Activity],
    letterboxd_subscriber_ids: Sequence[int],
    icons: StarIcons = FALLBACK_STAR_ICONS,
) -> list[ActivityMessage]:
    """One embed per Activity, up to 10 per message. The mentions go in the first
    message's content, on their own, and are left out when there are no
    Letterboxd subscribers; the embeds still post."""
    ordered = _in_posting_order(activities)
    chunks = [
        tuple(ordered[start : start + MAX_EMBEDS_PER_MESSAGE])
        for start in range(0, len(ordered), MAX_EMBEDS_PER_MESSAGE)
    ]
    if not chunks:
        return []
    first, *rest = chunks
    return [
        ActivityMessage(first, _mention_content(letterboxd_subscriber_ids), icons),
        *(ActivityMessage(chunk, icons=icons) for chunk in rest),
    ]


def _mention_content(letterboxd_subscriber_ids: Sequence[int]) -> str | None:
    if not letterboxd_subscriber_ids:
        return None
    return " ".join(f"<@{user_id}>" for user_id in letterboxd_subscriber_ids)
