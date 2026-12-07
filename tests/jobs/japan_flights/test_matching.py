import pytest

from discordstuff.jobs.japan_flights.models import DealSite
from discordstuff.jobs.japan_flights.sites import SITE_PROFILES, is_japan_flight_deal
from tests.jobs.japan_flights.fixtures import post

pytestmark = pytest.mark.unit

RFD_DEALS = {
    # Real RFD titles of Japan flight deals.
    "zipair-tokyo": ("[ZIPAIR] Vancouver to Tokyo Japan Direct $712 Return FEB and MAR 2026", ""),
    "shared-origin": ("[Air Canada] Vancouver/Toronto to Tokyo - $788-$954 round trip", ""),
    "origin-code": ("[WestJet] Vancouver (YVR)/Calgary (YYC) to Tokyo or Seoul - round trip", ""),
    "osaka": ("[Air Canada] Vancouver to Osaka / Kyoto, Japan - $917 CAD roundtrip", ""),
    "zip-air-spaced": ("[https://www.zipair.net/en] Zip Air released Vancouver-Tokyo return", ""),
    # Other wordings that should match.
    "uppercase-code": ("[Air Canada] YVR-KIX nonstop $917 return", ""),
    "lowercase-route": ("[Air Canada] yvr-nrt $850 return", ""),
    "smaller-city": ("[Air Canada] Vancouver to Hiroshima $990 roundtrip", ""),
    "western-canada": ("[WestJet] Western Canada to Japan sale - flights from $800", ""),
    "bc": ("[Flair] B.C. to Tokyo flights $699 return", ""),
    "no-origin-in-title": ("[ZIPAIR] Tokyo flights $699 return", "Flights from Vancouver only."),
    "asia-sale": ("[Air Canada] Vancouver to Asia sale - return fares", "Tokyo from $799."),
    "from-vancouver": ("[JAL] Tokyo and Osaka flights from Vancouver $900", ""),
    "one-way-and-return": ("[ZIPAIR] Vancouver to Tokyo $400 one-way, $750 return", ""),
    "bc-and-vancouver": ("[WestJet] Vancouver, BC to Tokyo $800 return", ""),
    "flight-and-hotel": ("[Air Canada Vacations] Vancouver to Tokyo flight + hotel $1500", ""),
    "fly-from-vancouver": ("[ZIPAIR] Fly Vancouver to Tokyo from $699", ""),
    # Sale titles that list where they leave from after the destination.
    "origins-after-japan": ("[Air Canada] Tokyo flights from Calgary/Vancouver $700 return", ""),
    "origin-list-last": ("[Air Canada] Japan sale from Toronto, Montreal, Calgary & Vancouver", ""),
    "vancouver-departures": ("[Zipair] Tokyo - $679 roundtrip - Vancouver departures", ""),
    "departing-vancouver": ("[ANA] Tokyo return flights departing Vancouver $700", ""),
    "codes-in-brackets": ("Tokyo $679 return (YVR, YYC)", ""),
    "japan-airlines-to-tokyo": ("Japan Airlines Vancouver to Tokyo $800 return", ""),
}
RFD_NON_DEALS = {
    "other-origin": ("[Air Canada] Calgary to Tokyo, Osaka - $684 to $718 roundtrip", ""),
    "other-origin-vancouver-in-text": (
        "[Air Canada] Calgary to Tokyo $684 return",
        "Also $720 from Vancouver.",
    ),
    "toronto-not-from-vancouver": (
        "[Air Canada] Toronto to Tokyo $800 return",
        "Not available from Vancouver.",
    ),
    "victoria-only": ("[WestJet] Victoria (YYJ) to Tokyo $850 return", ""),
    "victoria-bc": ("[WestJet] Victoria, B.C. to Tokyo $800 return", ""),
    "victoria-bc-no-dots": ("[WestJet] Victoria BC to Osaka flights $750 roundtrip", ""),
    "kelowna-bc": ("[WestJet] Kelowna, BC - Tokyo direct $900 return", ""),
    "victoria-bc-asia-sale": ("[Air Canada] Victoria, BC to Asia sale - return fares", "Tokyo."),
    "hotels-fly-from-vancouver": ("[Expedia] Japan hotels 30% off, fly from Vancouver", ""),
    "jr-pass": ("[Klook] JR Pass 7 days, fly into Tokyo from Vancouver", ""),
    "negated-departure": ("[ZIPAIR] Tokyo flights $699 return", "Sadly not from Vancouver."),
    "japan-only-on-the-way": (
        "[Philippine Airlines] Vancouver to Manila $900 return",
        "Connects via Tokyo.",
    ),
    "to-calgary": ("[WestJet] Tokyo to Calgary return $700", "Also Vancouver."),
    "esim": ("[chillaxsim.com] eSIM Japan : 3GB 7 Days for C$1.43", "Used it in Vancouver"),
    "ramen": ("[Ramen Danbo] Vancouver Japan-style ramen 2 for 1", ""),
    "japanese-is-not-japan": ("[Save On Foods] Japanese snacks 30% off", "Vancouver stores"),
    "vancouver-no-japan": ("[Air Canada] Vancouver to Seoul $700 return", ""),
    "lowercase-code-isnt-an-airport": ("[Walmart] Flights of oka tea, Vancouver", ""),
    "one-way-only": ("[ZIPAIR] Vancouver to Tokyo $380 one way", ""),
    "one-way-in-text": ("[ZIPAIR] Vancouver to Tokyo $380", "Fares are one-way."),
    "wrong-direction": ("[ZIPAIR] Tokyo to Vancouver $450 return", ""),
    "wrong-direction-codes": ("[ZIPAIR] NRT-YVR $450 return", ""),
    "wrong-direction-bracketed-code": ("[ZIPAIR] Tokyo (NRT) to Vancouver $450 return", ""),
    "asia-sale-not-japan": (
        "[Air Canada] Flights from Vancouver to Asia $800 return",
        "Seoul, Taipei. Not Japan.",
    ),
    "departure-excluded-in-text": (
        "[ZIPAIR] Tokyo flights $699 return",
        "Vancouver to Tokyo is excluded.",
    ),
    "fly-without-a-price": ("Vancouver Canucks tickets, fly to Japan?", ""),
    "japan-airlines-elsewhere": ("Japan Airlines Vancouver to Seoul fare sale", ""),
}


@pytest.mark.parametrize(("title", "summary"), RFD_DEALS.values(), ids=RFD_DEALS.keys())
def test_an_rfd_round_trip_flight_from_vancouver_to_japan_matches(title: str, summary: str) -> None:
    deal = post(DealSite.RFD, "1", title=title, summary=summary, tags=frozenset())

    assert is_japan_flight_deal(deal)


@pytest.mark.parametrize(("title", "summary"), RFD_NON_DEALS.values(), ids=RFD_NON_DEALS.keys())
def test_any_other_rfd_post_doesnt_match(title: str, summary: str) -> None:
    other = post(DealSite.RFD, "1", title=title, summary=summary, tags=frozenset())

    assert not is_japan_flight_deal(other)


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
def test_a_yvr_deals_post_is_matched_on_its_tags(tags: set[str], expected: bool) -> None:
    # Its title would match RFD's rules either way, so only the tags decide.
    deal = post(
        DealSite.YVR_DEALS,
        "1",
        title="Vancouver to Tokyo, Japan - $679 roundtrip",
        tags=frozenset(tags),
    )

    assert is_japan_flight_deal(deal) is expected


@pytest.mark.parametrize(
    ("title", "summary"),
    [("Vancouver to Tokyo - $380 one-way", ""), ("Vancouver to Tokyo - $380", "One way only.")],
    ids=["in-title", "in-text"],
)
def test_a_one_way_only_yvr_deals_post_doesnt_match(title: str, summary: str) -> None:
    deal = post(DealSite.YVR_DEALS, "1", title=title, summary=summary)

    assert not is_japan_flight_deal(deal)


def test_every_site_has_rules() -> None:
    assert set(SITE_PROFILES) == set(DealSite)
