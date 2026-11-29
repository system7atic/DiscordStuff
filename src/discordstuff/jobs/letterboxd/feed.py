import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.utils import parsedate_to_datetime

from discordstuff.jobs.letterboxd.models import FeedEntry

_NAMESPACES = {"letterboxd": "https://letterboxd.com", "dc": "http://purl.org/dc/elements/1.1/"}
# Only `watch` and `review` guids are Diary entries; lists and anything else are ignored.
_GUID_PATTERN = re.compile(r"^letterboxd-(?P<kind>watch|review)-(?P<entry_id>\d+)$")
_POSTER_PATTERN = re.compile(r'<img[^>]+src="(?P<url>[^"]+)"')


def _optional_text(item: ET.Element, path: str) -> str | None:
    node = item.find(path, _NAMESPACES)
    if node is None or node.text is None or not node.text.strip():
        return None
    return node.text.strip()


def _text(item: ET.Element, path: str) -> str:
    text = _optional_text(item, path)
    if text is None:
        raise ValueError(f"missing <{path}>")
    return text


def _parse_published_at(raw: str) -> datetime:
    # Letterboxd writes its own local offset (e.g. +1300), not UTC. An aware
    # datetime compares correctly with `seeded_at` whatever the offset.
    published_at = parsedate_to_datetime(raw)
    if published_at.tzinfo is None:
        raise ValueError(f"pubDate {raw!r} has no UTC offset")
    return published_at


def _parse_item(item: ET.Element) -> FeedEntry | None:
    guid = _GUID_PATTERN.match(_text(item, "guid"))
    if guid is None:
        return None
    poster = _POSTER_PATTERN.search(_optional_text(item, "description") or "")
    year = _optional_text(item, "letterboxd:filmYear")
    rating = _optional_text(item, "letterboxd:memberRating")
    watched_date = _optional_text(item, "letterboxd:watchedDate")
    return FeedEntry(
        entry_id=int(guid["entry_id"]),
        reviewed=guid["kind"] == "review",
        member_name=_text(item, "dc:creator"),
        film_title=_text(item, "letterboxd:filmTitle"),
        film_year=int(year) if year else None,
        rating=float(rating) if rating else None,
        rewatch=_optional_text(item, "letterboxd:rewatch") == "Yes",
        # Absent on a review posted without a watched date (verified 2026-11-29).
        watched_date=date.fromisoformat(watched_date) if watched_date else None,
        poster_url=poster["url"] if poster else None,
        link=_text(item, "link"),
        published_at=_parse_published_at(_text(item, "pubDate")),
    )


class FeedParseError(Exception):
    """The body isn't a readable Letterboxd RSS feed: not XML, not RSS (such as a
    bot-challenge page), or a Diary entry missing a field we rely on."""


def parse_feed(body: bytes) -> list[FeedEntry]:
    """The feed's Diary entries, in feed order. An empty feed is valid."""
    try:
        root = ET.fromstring(body)
        # A challenge or error page can be well-formed XML, so insist on RSS
        # rather than mistaking it for a feed with no entries.
        if root.tag != "rss" or root.find("channel") is None:
            raise FeedParseError(f"expected an RSS feed, got <{root.tag}>")
        entries = (_parse_item(item) for item in root.findall("./channel/item"))
        return [entry for entry in entries if entry is not None]
    except (ET.ParseError, ValueError, TypeError) as exc:
        raise FeedParseError(str(exc)) from exc
