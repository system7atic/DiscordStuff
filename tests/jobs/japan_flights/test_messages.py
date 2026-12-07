from dataclasses import replace

from discordstuff.jobs.japan_flights.discord.messages import (
    MAX_SUMMARY_LENGTH,
    MAX_TITLE_LENGTH,
    build_deal_messages,
    deal_embed,
)
from discordstuff.jobs.japan_flights.discord.samples import sample_deals
from discordstuff.jobs.japan_flights.models import DealSite
from tests.jobs.japan_flights.fixtures import T0, deal


def test_a_deal_card_shows_the_site_title_link_summary_and_date():
    post = replace(
        deal(DealSite.RFD, "100", title="[ZIPAIR] Vancouver to Tokyo $712"),
        summary="Book with *Skyscanner*",
    )

    embed = deal_embed(post)

    assert embed.author.name == "RedFlagDeals"
    assert embed.title == "[ZIPAIR] Vancouver to Tokyo $712"
    assert embed.url == post.url
    assert embed.description == r"Book with \*Skyscanner\*"
    assert embed.timestamp == T0


def test_long_titles_and_summaries_are_shortened_to_fit():
    post = replace(deal(DealSite.RFD, "1", title="T" * 400), summary="word " * 200)

    embed = deal_embed(post)

    assert len(embed.title) == MAX_TITLE_LENGTH
    assert len(embed.description) <= MAX_SUMMARY_LENGTH
    assert embed.description.endswith("…")


def test_an_empty_summary_leaves_the_description_off():
    assert deal_embed(deal(DealSite.YVR_DEALS, "1")).description is None


def test_subscribers_are_mentioned_once_above_up_to_ten_deals_a_message():
    deals = [deal(DealSite.RFD, str(n)) for n in range(12)]

    first, second = build_deal_messages(deals, [11, 22])

    assert first.content == "<@11> <@22>"
    assert len(first.deals) == 10
    assert second.content is None
    assert len(second.deals) == 2


def test_with_no_subscribers_deals_post_without_mentions():
    [message] = build_deal_messages([deal(DealSite.RFD, "1")], [])

    assert message.content is None


def test_only_user_mentions_can_ping():
    [message] = build_deal_messages([deal(DealSite.RFD, "1")], [11])

    allowed = message.to_send_kwargs()["allowed_mentions"]

    assert allowed.users is True
    assert allowed.everyone is False
    assert allowed.roles is False


def test_the_sample_deals_fit_one_message():
    assert len(build_deal_messages(sample_deals(), [11])) == 1
