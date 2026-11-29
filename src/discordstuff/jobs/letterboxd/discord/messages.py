"""Discord messages for Letterboxd Activity. Mirrors the look of the Cineplex
multi-theatre card, with the member in place of the Theatre, but shares no code
with it so the two jobs stay decoupled."""

from collections.abc import Sequence
from datetime import date
from itertools import groupby

import discord

from discordstuff.jobs.letterboxd.models import Activity

CARD_COLOUR = discord.Color.from_rgb(0, 224, 84)  # Letterboxd green
HEADER = "**New Letterboxd activity**"

# Discord caps a message's Components V2 tree at 40 components, counted
# recursively and including the container itself.
_MAX_COMPONENTS = 40
_CONTAINER_COST = 1
_HEADING_COST = 1
_SEPARATOR_COST = 1
# A Section with a Thumbnail accessory and 2 TextDisplays, or a lone TextDisplay.
_POSTER_ACTIVITY_COST = 4
_TEXT_ACTIVITY_COST = 1

_FULL_STAR, _HALF_STAR = "★", "½"


def _escape(text: str) -> str:
    # escape_markdown leaves brackets alone, which would break the film link.
    return discord.utils.escape_markdown(text).replace("[", "\\[").replace("]", "\\]")


def _stars(rating: float) -> str:
    whole = int(rating)
    return _FULL_STAR * whole + (_HALF_STAR if rating - whole >= 0.5 else "")


def _format_date(day: date) -> str:
    return f"{day.day} {day:%b} {day.year}"


def _title_line(activity: Activity) -> str:
    entry = activity.entry
    film = _escape(entry.film_title)
    if entry.film_year is not None:
        film = f"{film} ({entry.film_year})"
    line = f"[{film}]({entry.link})"
    return f"{line} {_stars(entry.rating)}" if entry.rating else line


def _detail_line(activity: Activity) -> str:
    watched = activity.entry.watched_date
    kind = activity.kind.value
    return f"{kind} · {_format_date(watched)}" if watched else kind


def _activity_item(activity: Activity) -> discord.ui.Item:
    title, detail = _title_line(activity), _detail_line(activity)
    # A Section needs an accessory, so an entry without a poster is plain text.
    if not activity.entry.poster_url:
        return discord.ui.TextDisplay(f"{title}\n{detail}")
    return discord.ui.Section(
        discord.ui.TextDisplay(title),
        discord.ui.TextDisplay(detail),
        accessory=discord.ui.Thumbnail(media=activity.entry.poster_url),
    )


def _cost(activity: Activity) -> int:
    return _POSTER_ACTIVITY_COST if activity.entry.poster_url else _TEXT_ACTIVITY_COST


def _member_groups(activities: Sequence[Activity]) -> list[list[Activity]]:
    """Members alphabetically by display name, each member's Activity oldest first."""
    ordered = sorted(
        activities,
        key=lambda a: (a.entry.member_name.casefold(), a.username, a.entry.published_at),
    )
    return [list(group) for _, group in groupby(ordered, key=lambda a: a.username)]


class _CardBuilder:
    """Fills cards in order, starting a continuation card rather than passing
    Discord's component limit, and never splitting one Activity."""

    def __init__(self) -> None:
        self.cards: list[discord.ui.Container] = []
        self._card: discord.ui.Container | None = None
        self._used = 0

    def _start_card(self) -> discord.ui.Container:
        card: discord.ui.Container = discord.ui.Container(accent_colour=CARD_COLOUR)
        self.cards.append(card)
        self._card, self._used = card, _CONTAINER_COST
        return card

    def _fits(self, cost: int) -> bool:
        return self._used + cost <= _MAX_COMPONENTS

    def add_member(self, heading: str, activities: list[Activity]) -> None:
        card = self._card
        first_cost = _SEPARATOR_COST + _HEADING_COST + _cost(activities[0])
        if card is not None and self._fits(first_cost):
            card.add_item(discord.ui.Separator())
            self._used += _SEPARATOR_COST
        else:
            card = self._start_card()
        card.add_item(discord.ui.TextDisplay(f"**{heading}**"))
        self._used += _HEADING_COST
        for activity in activities:
            if not self._fits(_cost(activity)):
                card = self._start_card()
                card.add_item(discord.ui.TextDisplay(f"**{heading}** (continued)"))
                self._used += _HEADING_COST
            card.add_item(_activity_item(activity))
            self._used += _cost(activity)


def build_activity_messages(
    activities: Sequence[Activity], letterboxd_subscriber_ids: Sequence[int]
) -> list[dict]:
    """The mentions go in their own message ahead of the card(s), since Discord
    doesn't allow `content` alongside a Components V2 view. It's left out when
    there are no Letterboxd subscribers, and the card still posts."""
    builder = _CardBuilder()
    for group in _member_groups(activities):
        builder.add_member(_escape(group[0].entry.member_name), group)

    messages: list[dict] = []
    if letterboxd_subscriber_ids:
        mentions = " ".join(f"<@{user_id}>" for user_id in letterboxd_subscriber_ids)
        messages.append({"content": f"{mentions} {HEADER}"})
    for card in builder.cards:
        view = discord.ui.LayoutView()
        view.add_item(card)
        messages.append({"view": view})
    return messages
