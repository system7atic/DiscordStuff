from discordstuff.jobs.japan_flights.client import DealFeedError
from discordstuff.jobs.japan_flights.job import JapanFlightsJob
from discordstuff.jobs.japan_flights.models import DealSite
from tests.jobs.japan_flights.fixtures import (
    FakeNotifier,
    FakePublisher,
    FakeSeen,
    FakeSource,
    deal,
)

RFD_DEAL = deal(DealSite.RFD, "100", title="[ZIPAIR] Vancouver to Tokyo $712 return", minutes=5)
RFD_OTHER = deal(DealSite.RFD, "101", title="[Amazon.ca] Cat wand $12", tags=frozenset())
YVR_DEAL = deal(DealSite.YVR_DEALS, "tokyo-679", minutes=1)
BOTH_SEEDED = (DealSite.RFD, DealSite.YVR_DEALS)


def _job(source: FakeSource, seen: FakeSeen, publisher: FakePublisher) -> JapanFlightsJob:
    return JapanFlightsJob(client=source, seen=seen, publisher=publisher)


async def test_the_first_read_of_each_site_records_its_deals_without_posting():
    seen, publisher = FakeSeen(), FakePublisher()
    source = FakeSource({DealSite.RFD: [RFD_DEAL, RFD_OTHER], DealSite.YVR_DEALS: [YVR_DEAL]})

    await _job(source, seen, publisher).run(FakeNotifier())

    assert publisher.posted == []
    assert seen.seeded == set(BOTH_SEEDED)
    # Only Japan flight deals are kept.
    assert seen.seen == {(DealSite.RFD, "100"), (DealSite.YVR_DEALS, "tokyo-679")}


async def test_a_site_whose_first_read_finds_no_deals_is_still_seeded():
    seen, publisher = FakeSeen(), FakePublisher()
    job = _job(FakeSource({DealSite.RFD: [RFD_OTHER]}), seen, publisher)

    await job.run(FakeNotifier())

    assert DealSite.RFD in seen.seeded


async def test_new_deals_from_both_sites_are_posted_oldest_first_and_recorded():
    seen, publisher = FakeSeen(BOTH_SEEDED), FakePublisher()
    source = FakeSource({DealSite.RFD: [RFD_DEAL, RFD_OTHER], DealSite.YVR_DEALS: [YVR_DEAL]})

    await _job(source, seen, publisher).run(FakeNotifier())

    assert publisher.posted == [YVR_DEAL, RFD_DEAL]
    assert seen.seen == {(DealSite.RFD, "100"), (DealSite.YVR_DEALS, "tokyo-679")}


async def test_a_deal_already_posted_isnt_posted_again():
    seen, publisher = FakeSeen(BOTH_SEEDED), FakePublisher()
    job = _job(FakeSource({DealSite.RFD: [RFD_DEAL]}), seen, publisher)

    await job.run(FakeNotifier())
    await job.run(FakeNotifier())

    assert publisher.posted == [RFD_DEAL]


async def test_one_site_failing_doesnt_stop_the_other():
    seen, publisher = FakeSeen(BOTH_SEEDED), FakePublisher()
    source = FakeSource({DealSite.RFD: DealFeedError("HTTP 403"), DealSite.YVR_DEALS: [YVR_DEAL]})

    await _job(source, seen, publisher).run(FakeNotifier())

    assert publisher.posted == [YVR_DEAL]


async def test_a_site_failing_three_polls_in_a_row_is_dmed_once_then_on_recovery():
    seen, publisher, notifier = FakeSeen(BOTH_SEEDED), FakePublisher(), FakeNotifier()
    source = FakeSource({DealSite.RFD: DealFeedError("HTTP 307 redirect to tollbit")})
    job = _job(source, seen, publisher)

    for _ in range(2):
        await job.run(notifier)
    assert notifier.errors == []

    for _ in range(3):
        await job.run(notifier)
    [alert] = notifier.errors
    assert "RedFlagDeals" in alert.title
    assert "tollbit" in alert.body

    source.feeds[DealSite.RFD] = []
    await job.run(notifier)
    await job.run(notifier)
    assert [error.title for error in notifier.errors][1:] == [
        "Japan flight deals: the RedFlagDeals feed works again"
    ]


async def test_a_short_failure_recovers_without_any_dm():
    notifier = FakeNotifier()
    source = FakeSource({DealSite.RFD: DealFeedError("timeout")})
    job = _job(source, FakeSeen(BOTH_SEEDED), FakePublisher())

    await job.run(notifier)
    source.feeds[DealSite.RFD] = []
    await job.run(notifier)

    assert notifier.errors == []


async def test_a_deal_discord_refuses_is_recorded_and_dmed_rather_than_retried():
    seen, notifier = FakeSeen(BOTH_SEEDED), FakeNotifier()
    publisher = FakePublisher(refuse=["100"])
    source = FakeSource({DealSite.RFD: [RFD_DEAL], DealSite.YVR_DEALS: [YVR_DEAL]})
    job = _job(source, seen, publisher)

    await job.run(notifier)
    await job.run(notifier)

    assert publisher.posted == [YVR_DEAL]
    assert (DealSite.RFD, "100") in seen.seen
    [alert] = notifier.errors
    assert "refused" in alert.title
    assert "ZIPAIR" in alert.body
