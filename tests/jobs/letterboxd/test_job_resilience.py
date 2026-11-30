"""How the Letterboxd job copes with partial posts, posts Discord refuses, a
Letterboxd-wide outage, bulk logging, and entries sliding back into the feed."""

from dataclasses import replace
from datetime import timedelta

import pytest

from discordstuff.jobs.letterboxd.client import FeedUnavailableError
from discordstuff.jobs.letterboxd.dedupe import FEED_LAG_ALLOWANCE, MAX_ACTIVITY_PER_MEMBER
from discordstuff.jobs.letterboxd.job import PublishInterruptedError
from discordstuff.jobs.letterboxd.models import FilmRatings, SecondOpinion
from discordstuff.jobs.letterboxd.outcomes import RefreshOutcome, RefreshStatus
from tests.jobs.letterboxd.fakes import T0, entry
from tests.jobs.letterboxd.test_job import AFTER_SEED, Harness

DAY = timedelta(days=1)


@pytest.fixture
def harness() -> Harness:
    return Harness()


def _titles(harness: Harness) -> list[str]:
    return [alert.title for alert in harness.notifier.errors]


# Posting


async def test_a_failure_partway_keeps_what_posted_and_retries_only_the_rest(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1), entry(2)]
    harness.publisher.fail_after = 1

    with pytest.raises(PublishInterruptedError, match="posted 1 of 2"):
        await harness.poll()
    harness.publisher.fail_after = None
    await harness.poll()

    assert harness.posted() == [[("alex", 1)], [("alex", 2)]]


async def test_activity_discord_refuses_is_skipped_dmed_and_never_blocks_the_rest(harness):
    await harness.follow("alex")
    await harness.follow("sam")
    harness.feeds.feeds["alex"] = [entry(1)]
    harness.feeds.feeds["sam"] = [entry(2, member_name="Sam")]
    harness.publisher.refuse = {1}

    await harness.poll()
    await harness.poll()

    assert harness.posted() == [[("sam", 2)]]
    [alert] = harness.notifier.errors
    assert alert.title == "Discord refused 1 Letterboxd post(s), so they were skipped"
    assert "alex: Past Lives (https://letterboxd.com/alex/film/1/)" in alert.body
    assert "400 Bad Request" in alert.body


async def test_a_refresh_whose_post_discord_refuses_says_so(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1)]
    harness.publisher.refuse = {1}

    outcome = await harness.refresh("alex")

    assert outcome == RefreshOutcome(RefreshStatus.NOT_POSTED, "alex")


async def test_a_refresh_that_partly_posts_reports_what_posted_and_dms(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1), entry(2)]
    harness.publisher.fail_after = 1

    outcome = await harness.refresh("alex")

    assert outcome == RefreshOutcome(RefreshStatus.POSTED, "alex", posted_count=1)
    assert _titles(harness) == ["Refresh of Letterboxd member 'alex' only partly posted"]


# A Letterboxd-wide outage


async def _follow_four(harness: Harness) -> None:
    for username in ("alex", "bea", "cal", "dee"):
        await harness.follow(username)
    harness.feeds.requested.clear()


async def test_an_outage_stops_the_cycle_and_dms_once_for_the_site_not_per_member(harness):
    await _follow_four(harness)
    for username in ("alex", "bea", "cal", "dee"):
        harness.feeds.feeds[username] = FeedUnavailableError("Letterboxd returned HTTP 403")

    for _ in range(5):
        await harness.poll()

    assert harness.feeds.requested == ["alex", "bea", "cal"] * 5
    assert _titles(harness) == ["Letterboxd is unreachable"]
    assert "HTTP 403" in harness.notifier.errors[0].body
    for member in await harness.members.list_all():
        assert member.consecutive_failures == 0


async def test_the_first_poll_after_an_outage_sends_one_recovery_dm(harness):
    await _follow_four(harness)
    for username in ("alex", "bea", "cal", "dee"):
        harness.feeds.feeds[username] = FeedUnavailableError("timeout")
    for _ in range(3):
        await harness.poll()

    for username in ("alex", "bea", "cal", "dee"):
        harness.feeds.feeds[username] = []
    await harness.poll()
    await harness.poll()

    assert _titles(harness) == ["Letterboxd is unreachable", "Letterboxd is reachable again"]


async def test_failures_after_a_successful_fetch_count_against_each_member(harness):
    await _follow_four(harness)
    for username in ("bea", "cal", "dee"):
        harness.feeds.feeds[username] = FeedUnavailableError("HTTP 503")

    await harness.poll()

    assert harness.feeds.requested == ["alex", "bea", "cal", "dee"]
    failures = {m.username: m.consecutive_failures for m in await harness.members.list_all()}
    assert failures == {"alex": 0, "bea": 1, "cal": 1, "dee": 1}


# Dedupe over time


async def test_an_unseen_entry_from_well_before_the_last_check_is_recorded_silently(harness):
    await harness.follow("alex")
    harness.clock.advance(DAY.total_seconds())
    harness.feeds.feeds["alex"] = []
    await harness.poll()

    # More than 50 were logged at once earlier; a deletion slides one back.
    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]
    await harness.poll()

    assert harness.posted() == []


async def test_an_entry_the_feed_was_slow_to_show_still_posts(harness):
    await harness.follow("alex")
    harness.clock.advance(DAY.total_seconds())
    harness.feeds.feeds["alex"] = []
    await harness.poll()

    late = T0 + DAY - FEED_LAG_ALLOWANCE + timedelta(minutes=1)
    harness.feeds.feeds["alex"] = [entry(1, published_at=late)]
    await harness.poll()

    assert harness.posted() == [[("alex", 1)]]


async def test_the_last_check_only_moves_on_once_the_activity_is_posted(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]
    harness.publisher.fail_with = RuntimeError("Discord is down")
    harness.clock.advance(DAY.total_seconds())
    with pytest.raises(PublishInterruptedError):
        await harness.poll()

    harness.publisher.fail_with = None
    harness.clock.advance(DAY.total_seconds())
    await harness.poll()

    assert harness.posted() == [[("alex", 1)]]
    assert (await harness.members.get("alex")).checked_at == T0 + 2 * DAY


async def test_a_bulk_log_posts_only_the_newest_and_never_the_rest(harness):
    await harness.follow("alex")
    count = MAX_ACTIVITY_PER_MEMBER + 2
    harness.feeds.feeds["alex"] = [
        entry(n, published_at=AFTER_SEED + timedelta(minutes=n)) for n in range(count)
    ]

    await harness.poll()
    await harness.poll()

    [post] = harness.posted()
    assert sorted(entry_id for _, entry_id in post) == list(range(2, count))


# Second opinions


class MarkingDecorator:
    async def add_to(self, activities):
        return [replace(a, second_opinion=SecondOpinion("x", FilmRatings())) for a in activities]


async def test_the_decorator_dresses_activity_before_posting_without_changing_dedupe(harness):
    harness.job._decorator = MarkingDecorator()
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1)]

    await harness.poll()
    await harness.poll()

    [[activity]] = harness.publisher.posts
    assert activity.second_opinion is not None
    assert harness.members.seen["alex"] == {1: False}
