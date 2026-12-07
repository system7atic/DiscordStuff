"""Reads each Deal site's Atom feed into Deal posts. A malformed entry is skipped
and logged rather than failing the whole feed."""

import html
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import datetime

from discordstuff.jobs.japan_flights.atom import ATOM, BadEntryError, entry_text
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.jobs.japan_flights.sites import SITE_RULES

logger = logging.getLogger(__name__)

# How much of a post's text is kept: enough for matching to find a mention of
# Vancouver below the opening lines, and longer than any card shows.
MAX_KEPT_SUMMARY_LENGTH = 1000
_TAG = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s+")


class FeedParseError(Exception):
    """The body isn't an Atom feed at all."""


def parse_feed(site: DealSite, body: bytes) -> list[DealPost]:
    """The feed's posts in feed order (newest first), each post once: YVR Deals
    sometimes lists the same post twice."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise FeedParseError(str(exc)) from exc
    if root.tag != f"{ATOM}feed":
        raise FeedParseError(f"expected an Atom feed, got <{root.tag}>")
    posts = list(_readable_posts(site, root))
    # Later indexes are assigned first, so each ID keeps its first index.
    first_index = {post.post_id: index for index, post in reversed(list(enumerate(posts)))}
    return [post for index, post in enumerate(posts) if first_index[post.post_id] == index]


def _readable_posts(site: DealSite, root: ET.Element) -> Iterator[DealPost]:
    for entry in root.iter(f"{ATOM}entry"):
        try:
            yield _parse_entry(site, entry)
        except BadEntryError as exc:
            logger.warning("Skipping malformed %s feed entry: %s", site.display_name, exc)


def _parse_entry(site: DealSite, entry: ET.Element) -> DealPost:
    post_id, url = SITE_RULES[site].identify(entry)
    return DealPost(
        site=site,
        post_id=post_id,
        title=_plain_text(entry_text(entry, "title")),
        url=url,
        published_at=_published_at(entry),
        summary=_plain_text(entry.findtext(f"{ATOM}content") or "")[:MAX_KEPT_SUMMARY_LENGTH],
        tags=frozenset(
            term.strip().lower()
            for category in entry.iter(f"{ATOM}category")
            if (term := category.get("term"))
        ),
    )


def _published_at(entry: ET.Element) -> datetime:
    raw = entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated") or ""
    try:
        published_at = datetime.fromisoformat(raw.strip())
    except ValueError:
        raise BadEntryError(f"unreadable date {raw!r}") from None
    if published_at.tzinfo is None:
        raise BadEntryError(f"date without a timezone {raw!r}")
    return published_at


def _plain_text(markup: str) -> str:
    """Tags dropped and entities decoded. Unescaped twice, since RFD escapes
    titles twice (`&amp;quot;`)."""
    text = html.unescape(html.unescape(_TAG.sub(" ", markup)))
    return _WHITESPACE.sub(" ", text).strip()
