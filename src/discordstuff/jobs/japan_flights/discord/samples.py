"""Fabricated deals for /test-japan-flights, so the card layout can be checked
without waiting for a real deal or pinging anyone. The titles mirror real ones
from each site."""

from datetime import UTC, datetime

from discordstuff.jobs.japan_flights.models import DealPost, DealSite


def sample_deals() -> list[DealPost]:
    return [
        DealPost(
            site=DealSite.YVR_DEALS,
            post_id="sample-yvrdeals",
            title="Vancouver to Tokyo, Japan - $679 to $954 CAD roundtrip [Nonstop Flights]",
            url="https://yvrdeals.com/vancouver-to-tokyo-japan-954-roundtrip",
            published_at=datetime(2026, 11, 23, 15, 24, tzinfo=UTC),
            summary=(
                "Zipair has dropped the price of their flights from Vancouver to Tokyo, Japan "
                "down to $679 CAD roundtrip including taxes. The flights are nonstop both ways "
                "into Narita (NRT). Zipair does not include anything in their base fares, other "
                "than a small piece of hand luggage."
            ),
            tags=frozenset({"vancouver", "yvr", "japan", "tokyo"}),
        ),
        DealPost(
            site=DealSite.RFD,
            post_id="sample-rfd",
            title=(
                "[ZIPAIR] Vancouver to Tokyo Japan Direct $712 Return FEB and MAR 2026 "
                "Limited Dates"
            ),
            url="https://forums.redflagdeals.com/viewtopic.php?t=2800776",
            published_at=datetime(2026, 2, 4, 4, 31, tzinfo=UTC),
            summary=(
                "It's very rare to get a return flight to Japan under $800, specially as we get "
                "close to the Sakura (Cherry Blossom) Season. Search with SkyScanner and book "
                "with 3rd party or for $85 more directly with ZIPAIR."
            ),
        ),
    ]
