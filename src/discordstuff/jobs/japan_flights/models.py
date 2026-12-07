from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class DealSite(Enum):
    """A site whose deal posts are watched, each read through its public Atom
    feed."""

    RFD = "rfd"
    YVR_DEALS = "yvrdeals"

    @property
    def display_name(self) -> str:
        return _DISPLAY_NAMES[self]

    @property
    def feed_url(self) -> str:
        return _FEED_URLS[self]


_DISPLAY_NAMES = {DealSite.RFD: "RedFlagDeals", DealSite.YVR_DEALS: "YVR Deals"}
_FEED_URLS = {
    # New threads in RFD's Hot Deals forum, where flight deals are posted: the
    # latest 15, about 8 hours' worth.
    DealSite.RFD: "https://forums.redflagdeals.com/feed/forum/9",
    # YVR Deals' latest posts, each tagged with its origin and destinations.
    DealSite.YVR_DEALS: "https://yvrdeals.com/atom/1",
}


@dataclass(frozen=True)
class DealPost:
    """One post on a Deal site: an RFD thread or a YVR Deals article."""

    site: DealSite
    # Stable per site: RFD's thread ID, or YVR Deals' entry ID.
    post_id: str
    title: str
    url: str
    published_at: datetime
    # The start of the post's text, as plain text.
    summary: str
    # The site's own lowercase tags, which only YVR Deals provides.
    tags: frozenset[str] = frozenset()
