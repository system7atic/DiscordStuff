"""RedFlagDeals' rules. Its Hot Deals forum is mostly not about travel, and has
no usable tags, so a post's wording decides."""

import re
from enum import Enum
from urllib.parse import parse_qs, urlparse

from discordstuff.jobs.japan_flights import wording
from discordstuff.jobs.japan_flights.atom import BadEntryError, Element, PostIdentity, entry_link
from discordstuff.jobs.japan_flights.models import DealPost

# RFD's link to a post from its start; `t` is the post's ID.
POST_URL = "https://forums.redflagdeals.com/viewtopic.php?t={post_id}"
# RFD titles open with the store or airline in brackets, e.g. "[Air Canada]".
_LEADING_TAGS = re.compile(r"^\s*(\[[^\]]*\]\s*)+")


class TitleOrigin(Enum):
    """Where a title says the flights leave from."""

    # Vancouver, or a sale from all of B.C. or Western Canada.
    VANCOUVER = "vancouver"
    # Only somewhere else in Canada, like "Calgary" or "Victoria, B.C.".
    ELSEWHERE = "elsewhere"
    # Nowhere in Canada, so the post's text has to say.
    UNNAMED = "unnamed"


def identify(entry: Element) -> PostIdentity:
    """RFD links to the post's first message (viewtopic.php?t=…&p=…#p…). Its
    `t` identifies the post, and links to it from the start."""
    link = entry_link(entry)
    post_ids = parse_qs(urlparse(link).query).get("t", [])
    if not post_ids or not post_ids[0].isdigit():
        raise BadEntryError(f"no post ID in {link!r}")
    return PostIdentity(post_ids[0], POST_URL.format(post_id=post_ids[0]))


def goes_vancouver_to_japan(post: DealPost) -> bool:
    """The title has to be about flying. Then either the title names Japan,
    leaving from Vancouver, or it's a Vancouver to Asia sale whose text names
    Japan."""
    if not wording.is_about_flying(post.title):
        return False
    route = wording.JAPANESE_AIRLINE_NAMES.sub(" ", _LEADING_TAGS.sub("", post.title))
    if wording.names_japan(route):
        return _leaves_vancouver(route, post.summary) and _heads_to_japan(route)
    return (
        _title_origin(route) is TitleOrigin.VANCOUVER
        and bool(wording.ASIA.search(route))
        and wording.says_japan(post.summary)
    )


def _leaves_vancouver(route: str, summary: str) -> bool:
    """Decided by the title when it names a Canadian origin. A title naming
    nowhere in Canada counts if the text says the flights leave Vancouver."""
    origin = _title_origin(route)
    if origin is TitleOrigin.UNNAMED:
        return wording.says_departs_vancouver(summary)
    return origin is TitleOrigin.VANCOUVER


def _title_origin(route: str) -> TitleOrigin:
    """Vancouver wins when the title names it. Otherwise any other Canadian
    origin rules it out, even with "B.C." ("Victoria, B.C. to Tokyo"), before a
    B.C.-wide or Western Canada sale counts."""
    if wording.VANCOUVER.search(route):
        return TitleOrigin.VANCOUVER
    if wording.OTHER_ORIGIN.search(route):
        return TitleOrigin.ELSEWHERE
    if wording.ORIGIN.search(route):
        return TitleOrigin.VANCOUVER
    return TitleOrigin.UNNAMED


def _heads_to_japan(route: str) -> bool:
    """False only for a title written as a route the other way, like "Tokyo to
    Vancouver" or "NRT-YVR". Sale titles often list where they leave from last
    ("Tokyo flights from Calgary/Vancouver", "Tokyo $679 return (YVR, YYC)"),
    and those still head to Japan."""
    if wording.FROM_ORIGIN.search(route) or wording.VANCOUVER_TO_JAPAN.search(route):
        return True
    return not wording.JAPAN_TO_VANCOUVER.search(route)
