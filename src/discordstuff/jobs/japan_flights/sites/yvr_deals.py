"""YVR Deals' rules. Every post is a flight deal from B.C., tagged with its
origin and destinations, so the tags decide."""

import xml.etree.ElementTree as ET

from discordstuff.jobs.japan_flights.atom import entry_link, entry_text
from discordstuff.jobs.japan_flights.models import DealPost

# Posts from Victoria or other B.C. airports alone carry neither: not from YVR.
ORIGIN_TAGS = frozenset({"vancouver", "yvr"})
JAPAN_TAG = "japan"


def identify(entry: ET.Element) -> tuple[str, str]:
    return entry_text(entry, "id"), entry_link(entry)


def goes_vancouver_to_japan(post: DealPost) -> bool:
    return JAPAN_TAG in post.tags and bool(post.tags & ORIGIN_TAGS)
