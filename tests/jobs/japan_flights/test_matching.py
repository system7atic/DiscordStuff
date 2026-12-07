from dataclasses import replace

import pytest

from discordstuff.jobs.japan_flights.matching import is_japan_flight_deal
from discordstuff.jobs.japan_flights.models import DealSite
from tests.jobs.japan_flights.fixtures import deal


@pytest.mark.parametrize(
    ("title", "summary", "expected"),
    [
        ("[ZIPAIR] Vancouver to Tokyo Japan Direct $712 Return FEB and MAR 2026", "", True),
        ("[Air Canada] Vancouver/Toronto to Tokyo - $788-$954 round trip", "", True),
        ("[WestJet] Vancouver (YVR)/Calgary (YYC) to Tokyo or Seoul - $755", "", True),
        ("[Air Canada] YVR to Osaka / Kyoto - $917 CAD roundtrip", "", True),
        ("[Air Canada] YVR-KIX nonstop $917 return", "", True),
        ("[Air Canada] Calgary to Tokyo, Osaka - $684", "Also $720 from Vancouver.", True),
        ("[Air Canada] Calgary to Tokyo, Osaka - $684 to $718 roundtrip", "", False),
        ("[chillaxsim.com] eSIM Japan : 3GB 7 Days for C$1.43", "", False),
        ("[Save On Foods] Japanese snacks 30% off", "Vancouver stores only", False),
        ("[Amazon.ca] Vancouver Canucks jersey $60", "", False),
        ("[Walmart] Pokemon cards from oka store, Vancouver", "", False),
    ],
    ids=[
        "zipair-tokyo",
        "shared-origin",
        "origin-code",
        "osaka",
        "airport-code",
        "vancouver-in-summary",
        "other-origin-only",
        "japan-no-vancouver",
        "japanese-is-not-japan",
        "vancouver-no-japan",
        "lowercase-code-isnt-an-airport",
    ],
)
def test_an_rfd_thread_needs_japan_in_its_title_and_vancouver_anywhere(title, summary, expected):
    post = replace(deal(DealSite.RFD, "1", title=title, tags=frozenset()), summary=summary)

    assert is_japan_flight_deal(post) is expected


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"vancouver", "yvr", "tokyo", "japan"}, True),
        ({"yvr", "japan"}, True),
        ({"victoria", "yyj", "japan"}, False),
        ({"seattle", "japan"}, False),
        ({"vancouver", "yvr", "paris", "france"}, False),
    ],
    ids=["vancouver-tokyo", "yvr-only", "victoria", "seattle", "not-japan"],
)
def test_a_yvr_deals_post_is_matched_on_its_tags(tags, expected):
    # Its title would match RFD's rules either way, so only the tags decide.
    post = deal(DealSite.YVR_DEALS, "1", title="Vancouver to Tokyo, Japan", tags=frozenset(tags))

    assert is_japan_flight_deal(post) is expected
