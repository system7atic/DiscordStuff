"""Every Deal site's feed and rules, in one registry. Each site's own rules live
in a module here; adding a site means a new DealSite, a module, and an entry in
SITE_PROFILES."""

from collections.abc import Callable
from dataclasses import dataclass

from discordstuff.jobs.japan_flights import wording
from discordstuff.jobs.japan_flights.atom import Element, PostIdentity
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.jobs.japan_flights.sites import rfd, yvr_deals


@dataclass(frozen=True)
class SiteProfile:
    """How a Deal site is read and judged. Its name is on the DealSite itself."""

    # Its public Atom feed, the only page the job reads.
    feed_url: str
    # Where a person can look for Japan flight deals the feed no longer holds.
    browse_url: str
    # The post's ID and the link to show, from one feed entry. Raises
    # BadEntryError when the entry lacks them.
    identify: Callable[[Element], PostIdentity]
    # The site's own test for a flight from Vancouver to Japan. Every site's
    # Japan flight deals must also be round trips, which is_japan_flight_deal
    # checks.
    goes_vancouver_to_japan: Callable[[DealPost], bool]
    # What the site is known to do with bots it turns away, for the block DM.
    block_note: str = ""


SITE_PROFILES: dict[DealSite, SiteProfile] = {
    DealSite.RFD: SiteProfile(
        # New posts in RFD's Hot Deals forum, where flight deals are posted:
        # the latest 15, about 8 hours' worth.
        feed_url="https://forums.redflagdeals.com/feed/forum/9",
        # Hot Deals filtered to the Travel > Flights category.
        browse_url="https://forums.redflagdeals.com/hot-deals-f9/?c=5159",
        identify=rfd.identify,
        goes_vancouver_to_japan=rfd.goes_vancouver_to_japan,
        block_note="RedFlagDeals sends bots it turns away to tollbit, its paid bot-access service.",
    ),
    DealSite.YVR_DEALS: SiteProfile(
        # YVR Deals' latest 5 posts, each tagged with its origin and destinations.
        feed_url="https://yvrdeals.com/atom/1",
        browse_url="https://yvrdeals.com/tag/japan",
        identify=yvr_deals.identify,
        goes_vancouver_to_japan=yvr_deals.goes_vancouver_to_japan,
    ),
}


def is_japan_flight_deal(post: DealPost) -> bool:
    """A round trip from Vancouver to Japan: nothing in the post may say it's one
    way only, and the site's own rules must find the route."""
    if wording.is_one_way_only(f"{post.title}\n{post.summary}"):
        return False
    return SITE_PROFILES[post.site].goes_vancouver_to_japan(post)
