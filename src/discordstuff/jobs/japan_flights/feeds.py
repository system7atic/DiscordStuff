"""Reads each Deal site's Atom feed into DealPosts. A malformed entry is skipped
and logged rather than failing the whole feed."""

import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import parse_qs, urlparse

from discordstuff.jobs.japan_flights.models import DealPost, DealSite

logger = logging.getLogger(__name__)

ATOM = "{http://www.w3.org/2005/Atom}"
RFD_THREAD_URL = "https://forums.redflagdeals.com/viewtopic.php?t={thread_id}"
# Longer than any summary shown, so trimming the shown one never cuts mid-word
# at a point this already cut.
MAX_SUMMARY_LENGTH = 1000
_TAG = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s+")


class FeedParseError(Exception):
    """The body isn't an Atom feed at all."""


class _BadEntryError(Exception):
    """One entry is missing something a DealPost needs."""


def parse_feed(site: DealSite, body: bytes) -> list[DealPost]:
    """The feed's posts in feed order (newest first), each post once."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise FeedParseError(str(exc)) from exc
    if root.tag != f"{ATOM}feed":
        raise FeedParseError(f"expected an Atom feed, got <{root.tag}>")
    posts: dict[str, DealPost] = {}
    for entry in root.iter(f"{ATOM}entry"):
        try:
            post = _parse_entry(site, entry)
        except _BadEntryError as exc:
            logger.warning("Skipping malformed %s feed entry: %s", site.display_name, exc)
            continue
        # YVR Deals sometimes lists the same post twice.
        posts.setdefault(post.post_id, post)
    return list(posts.values())


def _parse_entry(site: DealSite, entry: ET.Element) -> DealPost:
    link = _link(entry)
    post_id, url = _rfd_thread(link) if site is DealSite.RFD else (_text(entry, "id"), link)
    return DealPost(
        site=site,
        post_id=post_id,
        title=_plain_text(_text(entry, "title")),
        url=url,
        published_at=_published_at(entry),
        summary=_plain_text(entry.findtext(f"{ATOM}content") or "")[:MAX_SUMMARY_LENGTH],
        tags=frozenset(
            term.strip().lower()
            for category in entry.iter(f"{ATOM}category")
            if (term := category.get("term"))
        ),
    )


def _text(entry: ET.Element, name: str) -> str:
    value = (entry.findtext(f"{ATOM}{name}") or "").strip()
    if not value:
        raise _BadEntryError(f"no <{name}>")
    return value


def _link(entry: ET.Element) -> str:
    element = entry.find(f"{ATOM}link")
    href = (element.get("href") or "").strip() if element is not None else ""
    if urlparse(href).scheme not in ("http", "https"):
        raise _BadEntryError(f"no http(s) link, got {href!r}")
    return href


def _rfd_thread(link: str) -> tuple[str, str]:
    """RFD links to the thread's first post (viewtopic.php?t=…&p=…#p…). The
    thread ID identifies the post, and links to the thread from its start."""
    thread_ids = parse_qs(urlparse(link).query).get("t", [])
    if not thread_ids or not thread_ids[0].isdigit():
        raise _BadEntryError(f"no thread ID in {link!r}")
    return thread_ids[0], RFD_THREAD_URL.format(thread_id=thread_ids[0])


def _published_at(entry: ET.Element) -> datetime:
    raw = entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated") or ""
    try:
        published_at = datetime.fromisoformat(raw.strip())
    except ValueError:
        raise _BadEntryError(f"unreadable date {raw!r}") from None
    if published_at.tzinfo is None:
        raise _BadEntryError(f"date without a timezone {raw!r}")
    return published_at


def _plain_text(markup: str) -> str:
    """Tags dropped and entities decoded. Unescaped twice, since RFD escapes
    titles twice (`&amp;quot;`)."""
    text = html.unescape(html.unescape(_TAG.sub(" ", markup)))
    return _WHITESPACE.sub(" ", text).strip()
