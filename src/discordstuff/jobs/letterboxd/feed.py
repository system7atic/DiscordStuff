import logging
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.utils import parsedate_to_datetime

from discordstuff.jobs.letterboxd.models import FeedEntry

logger = logging.getLogger(__name__)

_NAMESPACES = {"letterboxd": "https://letterboxd.com", "dc": "http://purl.org/dc/elements/1.1/"}
# Only `watch` and `review` guids are Diary entries; lists and anything else are ignored.
_GUID_PATTERN = re.compile(r"^letterboxd-(?P<kind>[a-z]+)-(?P<entry_id>\d+)$")
# Only these guid kinds are Diary entries. Lists are known and ignored; any
# other kind, or a guid in another shape, is unrecognised.
_DIARY_KINDS = frozenset({"watch", "review"})
_IGNORED_KINDS = frozenset({"list"})
_POSTER_PATTERN = re.compile(r'<img[^>]+src="(?P<url>[^"]+)"')
# Discord rejects a whole message over one bad embed URL, so only plain web
# links within its length limit are passed on.
_WEB_URL_PATTERN = re.compile(r"^https?://\S+$")
MAX_URL_LENGTH = 2048


def _is_web_url(url: str) -> bool:
    return len(url) <= MAX_URL_LENGTH and _WEB_URL_PATTERN.match(url) is not None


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


def _link(item: ET.Element) -> str:
    link = _text(item, "link")
    if not _is_web_url(link):
        raise ValueError(f"<link> {link[:100]!r} isn't a web URL")
    return link


def _poster_url(item: ET.Element) -> str | None:
    poster = _POSTER_PATTERN.search(_optional_text(item, "description") or "")
    return poster["url"] if poster and _is_web_url(poster["url"]) else None


def _guid(item: ET.Element) -> tuple[str, re.Match[str] | None]:
    """The raw guid, and its parts if it's in the shape Letterboxd uses."""
    raw = _optional_text(item, "guid") or ""
    return raw, _GUID_PATTERN.match(raw)


def _parse_entry(item: ET.Element, guid: re.Match[str]) -> FeedEntry:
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
        liked=_optional_text(item, "letterboxd:memberLike") == "Yes",
        # Absent on a review posted without a watched date (verified 2026-11-29).
        watched_date=date.fromisoformat(watched_date) if watched_date else None,
        poster_url=_poster_url(item),
        link=_link(item),
        published_at=_parse_published_at(_text(item, "pubDate")),
    )


class FeedParseError(Exception):
    """The body isn't a readable Letterboxd RSS feed: not XML, not RSS (such as a
    bot-challenge page), or no Diary entry in it could be read."""


def _parse_items(items: list[ET.Element]) -> list[FeedEntry]:
    """Skips a Diary entry that can't be read, and an item it doesn't recognise,
    so one odd item doesn't stop the member's other Activity. If nothing but
    lists can be read, the format has probably changed (a renamed guid, say),
    which must fail loudly rather than look like an empty feed."""
    entries: list[FeedEntry] = []
    errors: list[str] = []
    for item in items:
        raw, guid = _guid(item)
        if guid is not None and guid["kind"] in _IGNORED_KINDS:
            continue
        if guid is None or guid["kind"] not in _DIARY_KINDS:
            # Logged at debug: a new kind alongside readable entries is harmless.
            logger.debug("Skipping unrecognised Letterboxd feed item %r", raw)
            errors.append(f"unrecognised guid {raw[:60]!r}")
            continue
        try:
            entries.append(_parse_entry(item, guid))
        except (ValueError, TypeError) as exc:
            logger.warning("Skipping unreadable Letterboxd Diary entry %s: %s", guid[0], exc)
            errors.append(f"{guid[0]}: {exc}")
    if errors and not entries:
        raise FeedParseError(
            f"no Diary entry could be read ({len(errors)} items failed): {errors[0]}"
        )
    return entries


def parse_feed(body: bytes) -> list[FeedEntry]:
    """The feed's Diary entries, in feed order. An empty feed is valid."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise FeedParseError(f"not XML: {exc}") from exc
    # A challenge or error page can be well-formed XML, so insist on RSS rather
    # than mistaking it for a feed with no entries.
    if root.tag != "rss" or root.find("channel") is None:
        raise FeedParseError(f"expected an RSS feed, got <{root.tag}>")
    return _parse_items(root.findall("./channel/item"))
