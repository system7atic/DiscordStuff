"""RedFlagDeals' rules. Its Hot Deals forum is mostly not about travel, and has
no usable tags, so a post's wording decides."""

import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlparse

from discordstuff.jobs.japan_flights import wording
from discordstuff.jobs.japan_flights.atom import BadEntryError, entry_link
from discordstuff.jobs.japan_flights.models import DealPost

# RFD's link to a post from its start; `t` is the post's ID.
POST_URL = "https://forums.redflagdeals.com/viewtopic.php?t={post_id}"
# RFD titles open with the store or airline in brackets, e.g. "[Air Canada]".
_LEADING_TAGS = re.compile(r"^\s*(\[[^\]]*\]\s*)+")


def identify(entry: ET.Element) -> tuple[str, str]:
    """RFD links to the post's first message (viewtopic.php?t=…&p=…#p…). Its
    `t` identifies the post, and links to it from the start."""
    link = entry_link(entry)
    post_ids = parse_qs(urlparse(link).query).get("t", [])
    if not post_ids or not post_ids[0].isdigit():
        raise BadEntryError(f"no post ID in {link!r}")
    return post_ids[0], POST_URL.format(post_id=post_ids[0])


def goes_vancouver_to_japan(post: DealPost) -> bool:
    """The title has to be about flying. Then either the title names Japan,
    leaving from Vancouver, or it's a Vancouver to Asia sale whose text names
    Japan."""
    if not wording.is_about_flying(post.title):
        return False
    route = _LEADING_TAGS.sub("", post.title)
    if wording.names_japan(route):
        return _leaves_vancouver(route, post.summary) and _heads_to_japan(route)
    return (
        _title_origin(route) is True
        and bool(wording.ASIA.search(route))
        and wording.names_japan(post.summary)
    )


def _leaves_vancouver(route: str, summary: str) -> bool:
    """Decided by the title when it names a Canadian origin. A title naming
    nowhere in Canada counts if the text says the flights leave Vancouver."""
    origin = _title_origin(route)
    return wording.says_departs_vancouver(summary) if origin is None else origin


def _title_origin(route: str) -> bool | None:
    """True if the title names Vancouver, or a sale from all of B.C. or Western
    Canada. False if it names only somewhere else, like "Calgary to Tokyo" or
    "Victoria, B.C. to Tokyo", even if the text mentions Vancouver. None if it
    names nowhere in Canada."""
    if wording.VANCOUVER.search(route):
        return True
    if wording.OTHER_ORIGIN.search(route):
        return False
    if wording.ORIGIN.search(route):
        return True
    return None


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
