"""YVR Deals' rules. Every post is a flight deal from B.C., tagged with its
origin and destinations, so the tags decide."""

from discordstuff.jobs.japan_flights.atom import Element, PostIdentity, entry_link, entry_text
from discordstuff.jobs.japan_flights.models import DealPost

# Posts from Victoria or other B.C. airports alone carry neither: not from YVR.
ORIGIN_TAGS = frozenset({"vancouver", "yvr"})
JAPAN_TAG = "japan"


def identify(entry: Element) -> PostIdentity:
    return PostIdentity(entry_text(entry, "id"), entry_link(entry))


def goes_vancouver_to_japan(post: DealPost) -> bool:
    return JAPAN_TAG in post.tags and bool(post.tags & ORIGIN_TAGS)
