from dataclasses import dataclass
from datetime import datetime
from enum import Enum


@dataclass(frozen=True)
class SiteDetails:
    display_name: str
    # Its public Atom feed, the only page the job reads.
    feed_url: str
    # Where a person can look for Japan flight deals the feed no longer holds.
    browse_url: str


class DealSite(Enum):
    """A site whose Deal posts are watched for Japan flight deals."""

    RFD = "rfd"
    YVR_DEALS = "yvrdeals"

    @property
    def details(self) -> SiteDetails:
        return _SITE_DETAILS[self]

    @property
    def display_name(self) -> str:
        return self.details.display_name


_SITE_DETAILS = {
    DealSite.RFD: SiteDetails(
        display_name="RedFlagDeals",
        # New posts in RFD's Hot Deals forum, where flight deals are posted:
        # the latest 15, about 8 hours' worth.
        feed_url="https://forums.redflagdeals.com/feed/forum/9",
        # Hot Deals filtered to the Travel > Flights category.
        browse_url="https://forums.redflagdeals.com/hot-deals-f9/?c=5159",
    ),
    DealSite.YVR_DEALS: SiteDetails(
        display_name="YVR Deals",
        # YVR Deals' latest 5 posts, each tagged with its origin and destinations.
        feed_url="https://yvrdeals.com/atom/1",
        browse_url="https://yvrdeals.com/tag/japan",
    ),
}


@dataclass(frozen=True)
class DealPost:
    """One post on a Deal site: a post in RFD's Hot Deals forum or a YVR Deals
    article."""

    site: DealSite
    # Stable per site: the ID RFD gives the post's thread, or YVR Deals' entry ID.
    post_id: str
    title: str
    url: str
    published_at: datetime
    # The start of the post's text, as plain text.
    summary: str
    # The site's own lowercase tags, which only YVR Deals provides.
    tags: frozenset[str] = frozenset()
