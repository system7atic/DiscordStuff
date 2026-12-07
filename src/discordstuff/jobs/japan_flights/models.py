from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class DealSite(Enum):
    """A site whose Deal posts are watched for Japan flight deals. Its name, feed
    and rules are in `sites.SITES`."""

    RFD = "rfd"
    YVR_DEALS = "yvrdeals"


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
    """When a Deal site was first read (and its deals recorded silently), and
    when it was last read."""

    seeded_at: datetime
    last_read_at: datetime
