"""Discord messages for Letterboxd Activity: one classic embed per Activity.
Shares no code with the Cineplex messages, so the two jobs stay decoupled."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import discord

from discordstuff.jobs.letterboxd.models import Activity, FilmRatings, SecondOpinion

EMBED_COLOUR = discord.Color.from_rgb(0, 224, 84)  # Letterboxd green
HEADER = "**New Letterboxd activity**"
# Discord allows at most 10 embeds per message.
MAX_EMBEDS_PER_MESSAGE = 10
# Discord's limits on an embed's title and author name. Over them, it rejects
# the whole message, so they're shortened instead.
MAX_TITLE_LENGTH = 256
MAX_AUTHOR_LENGTH = 256

_FULL_STAR, _HALF_STAR = "★", "½"


def _stars(rating: float) -> str:
    whole = int(rating)
    return _FULL_STAR * whole + (_HALF_STAR if rating - whole >= 0.5 else "")


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _format_date(day: date) -> str:
    return f"{day.day} {day:%b} {day.year}"


def _title(activity: Activity) -> str:
    entry = activity.entry
    film = discord.utils.escape_markdown(entry.film_title)
    title = f"{film} ({entry.film_year})" if entry.film_year is not None else film
    return _shorten(title, MAX_TITLE_LENGTH)


def _description(activity: Activity) -> str:
    watched = activity.entry.watched_date
    kind = activity.kind.value
    line = f"{kind} · {_format_date(watched)}" if watched else kind
    if activity.second_opinion:
        return f"{line}\n\n*{activity.second_opinion.remark}*"
    return line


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
    embed.set_author(name=_shorten(entry.member_name, MAX_AUTHOR_LENGTH))
    if entry.poster_url:
        embed.set_thumbnail(url=entry.poster_url)
    if activity.second_opinion:
        _add_second_opinion(embed, activity.second_opinion)
    if entry.rating:
        embed.set_footer(text=_stars(entry.rating))
    return embed


def _in_posting_order(activities: Sequence[Activity]) -> list[Activity]:
    """Members alphabetically by display name, each member's Activity oldest first."""
    return sorted(
        activities,
        key=lambda a: (a.entry.member_name.casefold(), a.username, a.entry.published_at),
    )


@dataclass(frozen=True)
class ActivityMessage:
    """One channel message and the Activity it carries, so each Activity can be
    recorded as soon as its own message is posted."""

    activities: tuple[Activity, ...]
    content: str | None = None

    def to_send_kwargs(self) -> dict[str, Any]:
        """Fresh embeds on every call, since discord.Embed is mutable."""
        kwargs: dict[str, Any] = {"embeds": [build_activity_embed(a) for a in self.activities]}
        if self.content:
            kwargs["content"] = self.content
        return kwargs


def build_activity_messages(
    activities: Sequence[Activity], letterboxd_subscriber_ids: Sequence[int]
) -> list[ActivityMessage]:
    """One embed per Activity, up to 10 per message. The mentions and header go
    in the first message's content, and are left out when there are no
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
        ActivityMessage(first, _mention_content(letterboxd_subscriber_ids)),
        *(ActivityMessage(chunk) for chunk in rest),
    ]


def _mention_content(letterboxd_subscriber_ids: Sequence[int]) -> str | None:
    if not letterboxd_subscriber_ids:
        return None
    mentions = " ".join(f"<@{user_id}>" for user_id in letterboxd_subscriber_ids)
    return f"{mentions} {HEADER}"
