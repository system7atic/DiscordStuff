"""RedFlagDeals' rules. Its Hot Deals forum is mostly not about travel, and has
no usable tags, so a post's wording decides."""

import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlparse

from discordstuff.jobs.japan_flights import wording
from discordstuff.jobs.japan_flights.atom import BadEntryError, entry_link
from discordstuff.jobs.japan_flights.models import DealPost

THREAD_URL = "https://forums.redflagdeals.com/viewtopic.php?t={thread_id}"
# RFD titles open with the store or airline in brackets, e.g. "[Air Canada]".
_LEADING_TAGS = re.compile(r"^\s*(\[[^\]]*\]\s*)+")


def identify(entry: ET.Element) -> tuple[str, str]:
    """RFD links to the post's first message (viewtopic.php?t=…&p=…#p…). Its
    thread ID identifies the post, and links to it from the start."""
    link = entry_link(entry)
    thread_ids = parse_qs(urlparse(link).query).get("t", [])
    if not thread_ids or not thread_ids[0].isdigit():
        raise BadEntryError(f"no thread ID in {link!r}")
    return thread_ids[0], THREAD_URL.format(thread_id=thread_ids[0])


def is_japan_flight_deal(post: DealPost) -> bool:
    """The title has to be about flying, and nothing may say it's one way
    only. Then either the title names Japan, leaving from Vancouver, or it's a
    Vancouver to Asia sale whose text names Japan."""
    if not wording.is_about_flying(post.title):
        return False
    if wording.is_one_way_only(f"{post.title}\n{post.summary}"):
        return False
    route = _LEADING_TAGS.sub("", post.title)
    if wording.names_japan(route):
        return _leaves_vancouver(route, post.summary) and _heads_to_japan(route)
    return (
        bool(wording.ORIGIN.search(route))
        and bool(wording.ASIA.search(route))
        and wording.names_japan(post.summary)
    )


def _leaves_vancouver(route: str, summary: str) -> bool:
    """The title names Vancouver (or B.C., or Western Canada). A title naming
    only somewhere else, like "Calgary to Tokyo", doesn't count, even if the
    text mentions Vancouver. A title naming nowhere in Canada counts if the
    text says the flights leave Vancouver."""
    if wording.ORIGIN.search(route):
        return True
    if wording.OTHER_ORIGIN.search(route):
        return False
    return wording.says_departs_vancouver(summary)


def _heads_to_japan(route: str) -> bool:
    """False for a title going the other way, like "Tokyo to Vancouver": one
    that names Vancouver only after every Japanese place, without "from"."""
    origin = wording.ORIGIN.search(route)
    if origin is None or wording.FROM_ORIGIN.search(route):
        return True
    places = [*wording.JAPAN_PLACES.finditer(route), *wording.JAPAN_AIRPORT_CODES.finditer(route)]
    return any(place.start() > origin.start() for place in places) or bool(
        wording.YVR_TO_JAPAN_ROUTE.search(route)
    )
