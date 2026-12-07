from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Self


class DealSite(Enum):
    """A site whose Deal posts are watched for Japan flight deals. Its feed and
    rules are in `sites.SITE_PROFILES`."""

    # The value is the site's key in the database; then its name to show.
    RFD = ("rfd", "RedFlagDeals")
    YVR_DEALS = ("yvrdeals", "YVR Deals")

    display_name: str

    def __new__(cls, key: str, display_name: str) -> Self:
        member = object.__new__(cls)
        member._value_ = key
        member.display_name = display_name
        return member


@dataclass(frozen=True)
class DealPost:
    """One post on a Deal site: a post in RFD's Hot Deals forum or a YVR Deals
    article."""

    site: DealSite
    # Stable per site: the `t` in RFD's link to the post, or YVR Deals' entry ID.
    post_id: str
    title: str
    url: str
    published_at: datetime
    # The start of the post's text, as plain text.
    summary: str
    # The site's own lowercase tags, which only YVR Deals provides.
    tags: frozenset[str] = frozenset()


@dataclass(frozen=True)
class PublishResult:
    """Japan flight deals that are done with: posted, or refused by Discord for
    good with the reason why."""

    deals: tuple[DealPost, ...]
    rejection: str | None = None


@dataclass(frozen=True)
class SiteReads:
    """When a Deal site was first read (and its Japan flight deals recorded
    silently), and when it was last read."""

    seeded_at: datetime
    last_read_at: datetime
