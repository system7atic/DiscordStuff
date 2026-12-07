import pytest

from discordstuff.jobs.japan_flights.discord.messages import (
    MAX_SHOWN_SUMMARY_LENGTH,
    MAX_TITLE_LENGTH,
    DealMessage,
    chunk_deals,
    deal_embed,
    mentions,
)
from discordstuff.jobs.japan_flights.discord.samples import sample_deals
from discordstuff.jobs.japan_flights.models import DealSite
from discordstuff.jobs.japan_flights.sites import is_japan_flight_deal
from tests.jobs.japan_flights.fixtures import T0, post

pytestmark = pytest.mark.unit


def test_a_deal_card_shows_the_site_title_link_summary_and_date() -> None:
    deal = post(DealSite.RFD, "100", title="[ZIPAIR] Vancouver to Tokyo $712", summary="Use *it*")

    embed = deal_embed(deal)

    assert embed.author.name == "RedFlagDeals"
    assert embed.title == r"[ZIPAIR] Vancouver to Tokyo $712"
    assert embed.url == deal.url
    assert embed.description == r"Use \*it\*"
    assert embed.timestamp == T0


def test_long_titles_and_summaries_are_shortened_to_fit() -> None:
    deal = post(DealSite.RFD, "1", title="T" * 400, summary="word " * 200)

    embed = deal_embed(deal)

    assert embed.title is not None and len(embed.title) == MAX_TITLE_LENGTH
    assert embed.description is not None
    assert len(embed.description) <= MAX_SHOWN_SUMMARY_LENGTH
    assert embed.description.endswith("…")


def test_an_empty_summary_leaves_the_description_off() -> None:
    assert deal_embed(post(DealSite.YVR_DEALS, "1")).description is None


def test_deals_are_grouped_up_to_ten_a_message() -> None:
    deals = [post(DealSite.RFD, str(n)) for n in range(12)]

    assert [len(chunk) for chunk in chunk_deals(deals)] == [10, 2]


def test_mentions_name_every_subscriber_or_nobody() -> None:
    assert mentions([11, 22]) == "<@11> <@22>"
    assert mentions([]) is None


def test_only_user_mentions_can_ping() -> None:
    message = DealMessage((post(DealSite.RFD, "1"),), "<@11>")

    allowed = message.to_send_kwargs()["allowed_mentions"]

    assert allowed.users is True
    assert allowed.everyone is False
    assert allowed.roles is False


def test_the_sample_deals_fit_one_message_and_are_real_japan_flight_deals() -> None:
    deals = sample_deals()

    assert len(chunk_deals(deals)) == 1
    assert all(is_japan_flight_deal(deal) for deal in deals)
