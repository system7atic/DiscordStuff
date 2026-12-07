"""Each Deal site's own rules, in one module per site. Adding a site means a new
DealSite (with its details in models.py), a module here, and an entry in
SITE_RULES."""

import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass

from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.jobs.japan_flights.sites import rfd, yvr_deals


@dataclass(frozen=True)
class SiteRules:
    # The post's ID and the link to show, from one feed entry. Raises
    # BadEntryError when the entry lacks them.
    identify: Callable[[ET.Element], tuple[str, str]]
    is_japan_flight_deal: Callable[[DealPost], bool]


SITE_RULES: dict[DealSite, SiteRules] = {
    DealSite.RFD: SiteRules(rfd.identify, rfd.is_japan_flight_deal),
    DealSite.YVR_DEALS: SiteRules(yvr_deals.identify, yvr_deals.is_japan_flight_deal),
}


def is_japan_flight_deal(post: DealPost) -> bool:
    return SITE_RULES[post.site].is_japan_flight_deal(post)
