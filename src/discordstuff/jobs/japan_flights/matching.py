"""Which Deal posts are a Japan flight deal: from Vancouver to anywhere in
Japan."""

import re

from discordstuff.jobs.japan_flights.models import DealPost, DealSite

# YVR Deals tags every post with its origin and destination countries.
YVR_DEALS_ORIGIN_TAGS = frozenset({"vancouver", "yvr"})
YVR_DEALS_JAPAN_TAG = "japan"

# RFD has no usable tags, so its titles are matched instead. Words match in any
# case; airport codes only in capitals, since "oka" or "fuk" are parts of words.
_JAPAN_WORDS = re.compile(
    r"\b(japan|tokyo|osaka|kyoto|sapporo|hokkaido|fukuoka|okinawa|naha|nagoya|"
    r"narita|haneda|kansai)\b",
    re.IGNORECASE,
)
_JAPAN_AIRPORT_CODES = re.compile(r"\b(NRT|HND|KIX|ITM|CTS|FUK|OKA|NGO)\b")
_VANCOUVER = re.compile(r"\b(vancouver|yvr)\b", re.IGNORECASE)


def is_japan_flight_deal(post: DealPost) -> bool:
    if post.site is DealSite.YVR_DEALS:
        return YVR_DEALS_JAPAN_TAG in post.tags and bool(post.tags & YVR_DEALS_ORIGIN_TAGS)
    return _names_japan(post.title) and bool(
        _VANCOUVER.search(post.title) or _VANCOUVER.search(post.summary)
    )


def _names_japan(text: str) -> bool:
    return bool(_JAPAN_WORDS.search(text) or _JAPAN_AIRPORT_CODES.search(text))
