import pytest

from discordstuff.jobs.japan_flights.client import (
    DealSiteError,
    RateLimitedError,
    SiteBlockedError,
)
from discordstuff.jobs.japan_flights.job import JapanFlightsJob, SiteCheckError
from discordstuff.jobs.japan_flights.models import DealSite
from discordstuff.jobs.japan_flights.posting import PublishInterruptedError
from tests.jobs.japan_flights.fixtures import (
    T0,
    FakeClock,
    FakeFetcher,
    FakeNotifier,
    FakePublisher,
    FakeSeen,
    post,
)

pytestmark = pytest.mark.unit

# Published after T0, when FakeSeen says the seeded sites were last read, so
# none of them reads as a gap.
RFD_DEAL = post(DealSite.RFD, "100", title="[ZIPAIR] Vancouver to Tokyo $712 return", minutes=5)
RFD_OTHER = post(DealSite.RFD, "101", title="[Amazon.ca] Cat wand $12", tags=frozenset())
RFD_OLD = post(DealSite.RFD, "99", title="[Amazon.ca] Old deal", tags=frozenset(), minutes=-60)
YVR_DEAL = post(DealSite.YVR_DEALS, "tokyo-679", minutes=1)
YVR_OLD = post(DealSite.YVR_DEALS, "paris", tags=frozenset({"vancouver"}), minutes=-600)
BOTH_SEEDED = (DealSite.RFD, DealSite.YVR_DEALS)


def _job(
    fetcher: FakeFetcher, seen: FakeSeen, publisher: FakePublisher, clock: FakeClock | None = None
) -> JapanFlightsJob:
    return JapanFlightsJob(fetcher, seen, publisher, clock or FakeClock(T0))


def _feeds(rfd: list | Exception | None = None, yvr: list | Exception | None = None) -> FakeFetcher:
    """Each site's feed, reaching back past T0 by default so there's no gap."""
    return FakeFetcher(
        {
            DealSite.RFD: [RFD_OLD] if rfd is None else rfd,
            DealSite.YVR_DEALS: [YVR_OLD] if yvr is None else yvr,
        }
    )


async def test_the_first_read_of_each_site_records_its_deals_without_posting() -> None:
    seen, publisher = FakeSeen(), FakePublisher()
    fetcher = _feeds(rfd=[RFD_DEAL, RFD_OTHER], yvr=[YVR_DEAL])

    await _job(fetcher, seen, publisher).run(FakeNotifier())

    assert publisher.posted == []
    assert set(seen.reads_by_site) == set(BOTH_SEEDED)
    # Only Japan flight deals are kept.
    assert seen.seen == {(DealSite.RFD, "100"), (DealSite.YVR_DEALS, "tokyo-679")}


async def test_a_site_whose_first_read_finds_no_deals_is_still_seeded() -> None:
    seen = FakeSeen()

    await _job(_feeds(rfd=[RFD_OTHER]), seen, FakePublisher()).run(FakeNotifier())

    assert DealSite.RFD in seen.reads_by_site


async def test_new_deals_from_both_sites_are_posted_oldest_first_and_recorded() -> None:
    seen, publisher, notifier = FakeSeen(BOTH_SEEDED), FakePublisher(), FakeNotifier()
    fetcher = _feeds(rfd=[RFD_DEAL, RFD_OTHER, RFD_OLD], yvr=[YVR_DEAL, YVR_OLD])

    await _job(fetcher, seen, publisher).run(notifier)

    assert publisher.posted == [YVR_DEAL, RFD_DEAL]
    assert seen.seen == {(DealSite.RFD, "100"), (DealSite.YVR_DEALS, "tokyo-679")}
    assert notifier.errors == []


async def test_a_deal_already_posted_isnt_posted_again() -> None:
    seen, publisher = FakeSeen(BOTH_SEEDED), FakePublisher()
    job = _job(_feeds(rfd=[RFD_DEAL, RFD_OLD]), seen, publisher)

    await job.run(FakeNotifier())
    await job.run(FakeNotifier())

    assert publisher.posted == [RFD_DEAL]


async def test_a_deal_published_before_the_site_was_first_read_is_never_posted() -> None:
    # Say the rules widened since seeding: an old post that didn't count then
    # but does now is still in the feed, and was never recorded.
    seen, publisher = FakeSeen(BOTH_SEEDED), FakePublisher()
    old_deal = post(DealSite.RFD, "98", title="[ZIPAIR] Vancouver to Tokyo $650 return", minutes=-5)

    await _job(_feeds(rfd=[RFD_DEAL, old_deal, RFD_OLD]), seen, publisher).run(FakeNotifier())

    assert publisher.posted == [RFD_DEAL]


async def test_a_feed_that_no_longer_reaches_the_last_read_dms_that_deals_may_be_missed() -> None:
    seen, notifier, clock = FakeSeen(BOTH_SEEDED), FakeNotifier(), FakeClock(T0)
    clock.advance(minutes=600)
    # The bot was off: its last read was T0, and RFD's oldest post is newer.
    fetcher = _feeds(rfd=[RFD_DEAL])

    await _job(fetcher, seen, FakePublisher(), clock).run(notifier)
    await _job(fetcher, seen, FakePublisher(), clock).run(notifier)

    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: some on RedFlagDeals may have been missed"
    assert "2026-12-06 12:00 UTC" in dm.body
    assert dm.url == "https://forums.redflagdeals.com/hot-deals-f9/?c=5159"
    assert seen.reads_by_site[DealSite.RFD].last_read_at == clock.now


async def test_one_site_failing_doesnt_stop_the_other() -> None:
    publisher = FakePublisher()
    fetcher = _feeds(rfd=DealSiteError("HTTP 500"), yvr=[YVR_DEAL, YVR_OLD])

    await _job(fetcher, FakeSeen(BOTH_SEEDED), publisher).run(FakeNotifier())

    assert publisher.posted == [YVR_DEAL]


async def test_a_site_failing_three_polls_in_a_row_is_dmed_once_then_on_recovery() -> None:
    notifier = FakeNotifier()
    fetcher = _feeds(rfd=DealSiteError("HTTP 500"))
    job = _job(fetcher, FakeSeen(BOTH_SEEDED), FakePublisher())

    for _ in range(2):
        await job.run(notifier)
    assert notifier.errors == []

    for _ in range(3):
        await job.run(notifier)
    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: the RedFlagDeals feed keeps failing"
    assert "HTTP 500" in dm.body
    assert "may have been missed" in dm.body

    fetcher.feeds[DealSite.RFD] = [RFD_OLD]
    await job.run(notifier)
    await job.run(notifier)
    assert [error.title for error in notifier.errors][1:] == [
        "Japan flight deals: RedFlagDeals works again"
    ]


async def test_a_short_failure_recovers_without_any_dm() -> None:
    notifier = FakeNotifier()
    fetcher = _feeds(rfd=DealSiteError("timeout"))
    job = _job(fetcher, FakeSeen(BOTH_SEEDED), FakePublisher())

    await job.run(notifier)
    fetcher.feeds[DealSite.RFD] = [RFD_OLD]
    await job.run(notifier)

    assert notifier.errors == []


async def test_a_site_blocking_the_bot_is_dmed_straight_away_and_explained() -> None:
    notifier = FakeNotifier()
    blocked = SiteBlockedError("HTTP 307 redirect to https://tollbit.redflagdeals.com/feed/forum/9")
    job = _job(_feeds(rfd=blocked), FakeSeen(BOTH_SEEDED), FakePublisher())

    for _ in range(4):
        await job.run(notifier)

    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: RedFlagDeals is blocking the bot"
    assert "tollbit.redflagdeals.com" in dm.body
    assert "paid bot-access service" in dm.body
    assert "doesn't follow or get around" in dm.body


async def test_a_block_after_an_unrelated_failure_is_still_explained() -> None:
    notifier = FakeNotifier()
    fetcher = _feeds(rfd=DealSiteError("HTTP 500"))
    job = _job(fetcher, FakeSeen(BOTH_SEEDED), FakePublisher())

    for _ in range(3):
        await job.run(notifier)
    fetcher.feeds[DealSite.RFD] = SiteBlockedError("HTTP 307 redirect to https://tollbit.example")
    await job.run(notifier)
    await job.run(notifier)

    assert [dm.title for dm in notifier.errors] == [
        "Japan flight deals: the RedFlagDeals feed keeps failing",
        "Japan flight deals: RedFlagDeals is blocking the bot",
    ]


async def test_a_site_answering_429_three_polls_in_a_row_is_dmed() -> None:
    notifier, clock = FakeNotifier(), FakeClock(T0)
    job = _job(_feeds(rfd=RateLimitedError(60)), FakeSeen(BOTH_SEEDED), FakePublisher(), clock)

    for _ in range(3):
        await job.run(notifier)
        clock.advance(minutes=2)

    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: the RedFlagDeals feed keeps failing"
    assert "429" in dm.body


async def test_a_429_skips_the_site_until_the_wait_is_over_without_a_dm() -> None:
    notifier, clock = FakeNotifier(), FakeClock(T0)
    fetcher = _feeds(rfd=RateLimitedError(600))
    job = _job(fetcher, FakeSeen(BOTH_SEEDED), FakePublisher(), clock)

    await job.run(notifier)
    clock.advance(minutes=5)
    await job.run(notifier)
    assert fetcher.requests.count(DealSite.RFD) == 1

    clock.advance(minutes=6)
    fetcher.feeds[DealSite.RFD] = [RFD_OLD]
    await job.run(notifier)
    assert fetcher.requests.count(DealSite.RFD) == 2
    assert notifier.errors == []


async def test_a_deal_discord_refuses_is_recorded_and_dmed_rather_than_retried() -> None:
    seen, notifier = FakeSeen(BOTH_SEEDED), FakeNotifier()
    publisher = FakePublisher(refuse=["100"])
    job = _job(_feeds(rfd=[RFD_DEAL, RFD_OLD], yvr=[YVR_DEAL, YVR_OLD]), seen, publisher)

    await job.run(notifier)
    await job.run(notifier)

    assert publisher.posted == [YVR_DEAL]
    assert (DealSite.RFD, "100") in seen.seen
    [dm] = notifier.errors
    assert "refused" in dm.title
    assert "ZIPAIR" in dm.body


async def test_deals_discord_refuses_in_one_poll_are_dmed_together() -> None:
    notifier = FakeNotifier()
    publisher = FakePublisher(refuse=["100", "tokyo-679"])
    fetcher = _feeds(rfd=[RFD_DEAL, RFD_OLD], yvr=[YVR_DEAL, YVR_OLD])

    await _job(fetcher, FakeSeen(BOTH_SEEDED), publisher).run(notifier)

    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: Discord refused 2 of them, so they were skipped"
    assert "ZIPAIR" in dm.body and "https://example.com/tokyo-679" in dm.body


async def test_an_unexpected_error_reading_one_site_doesnt_stop_the_other() -> None:
    publisher, notifier = FakePublisher(), FakeNotifier()
    job = _job(
        _feeds(rfd=ValueError("a bug"), yvr=[YVR_DEAL, YVR_OLD]), FakeSeen(BOTH_SEEDED), publisher
    )

    for _ in range(3):
        await job.run(notifier)

    assert publisher.posted == [YVR_DEAL]
    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: the RedFlagDeals feed keeps failing"
    assert "unexpected error" in dm.body and "a bug" in dm.body


async def test_a_site_isnt_marked_read_until_its_new_deals_are_posted() -> None:
    """Otherwise a long Discord outage could lose deals with no missed-deal DM."""
    seen, clock = FakeSeen(BOTH_SEEDED), FakeClock(T0)
    clock.advance(minutes=30)
    fetcher = _feeds(rfd=[RFD_DEAL, RFD_OLD])
    job = _job(fetcher, seen, FakePublisher(fail_on=["100"]), clock)

    with pytest.raises(PublishInterruptedError):
        await job.run(FakeNotifier())

    assert seen.reads_by_site[DealSite.RFD].last_read_at == T0
    # A site with nothing new to post is marked read either way.
    assert seen.reads_by_site[DealSite.YVR_DEALS].last_read_at == clock.now


async def test_posting_that_fails_partway_says_how_many_deals_went_out() -> None:
    seen = FakeSeen(BOTH_SEEDED)
    fetcher = _feeds(rfd=[RFD_DEAL, RFD_OLD], yvr=[YVR_DEAL, YVR_OLD])
    job = _job(fetcher, seen, FakePublisher(fail_on=["100"]))

    with pytest.raises(PublishInterruptedError, match="posted 1 of 2 new Japan flight deals"):
        await job.run(FakeNotifier())

    assert (DealSite.YVR_DEALS, "tokyo-679") in seen.seen
    assert (DealSite.RFD, "100") not in seen.seen


async def test_a_gap_is_dmed_once_even_while_posting_keeps_failing() -> None:
    seen, notifier, clock = FakeSeen(BOTH_SEEDED), FakeNotifier(), FakeClock(T0)
    clock.advance(minutes=600)
    # RFD's feed no longer reaches back to T0, and its new deal can't post.
    job = _job(_feeds(rfd=[RFD_DEAL]), seen, FakePublisher(fail_on=["100"]), clock)

    for _ in range(3):
        with pytest.raises(PublishInterruptedError):
            await job.run(notifier)

    [dm] = notifier.errors
    assert dm.title == "Japan flight deals: some on RedFlagDeals may have been missed"


async def test_a_database_error_checking_one_site_doesnt_stop_the_other() -> None:
    publisher = FakePublisher()
    seen = FakeSeen(BOTH_SEEDED, broken=[DealSite.RFD])
    fetcher = _feeds(rfd=[RFD_DEAL, RFD_OLD], yvr=[YVR_DEAL, YVR_OLD])

    with pytest.raises(SiteCheckError, match="checking RedFlagDeals failed"):
        await _job(fetcher, seen, publisher).run(FakeNotifier())

    assert publisher.posted == [YVR_DEAL]


async def test_a_block_dm_only_names_tollbit_for_the_site_known_to_use_it() -> None:
    notifier = FakeNotifier()
    blocked = SiteBlockedError("HTTP 403")
    fetcher = _feeds(rfd=blocked, yvr=blocked)

    await _job(fetcher, FakeSeen(BOTH_SEEDED), FakePublisher()).run(notifier)

    rfd_dm, yvr_dm = notifier.errors
    assert "tollbit" in rfd_dm.body
    assert "tollbit" not in yvr_dm.body
    assert yvr_dm.title == "Japan flight deals: YVR Deals is blocking the bot"


async def test_an_unexpected_error_is_logged_once_with_its_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    job = _job(_feeds(rfd=ValueError("a bug")), FakeSeen(BOTH_SEEDED), FakePublisher())

    await job.run(FakeNotifier())

    [record] = [r for r in caplog.records if "a bug" in r.getMessage() or r.exc_info]
    assert record.exc_info is not None and isinstance(record.exc_info[1], ValueError)
