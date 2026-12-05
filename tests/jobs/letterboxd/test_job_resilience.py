"""How the Letterboxd job copes with partial posts, posts Discord refuses, a
Letterboxd-wide outage, bulk logging, and entries sliding back into the feed."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import pytest

from discordstuff.jobs.letterboxd import posting
from discordstuff.jobs.letterboxd.client import (
    FeedUnavailableError,
    MemberNotFoundError,
    RateLimitedError,
)
from discordstuff.jobs.letterboxd.dedupe import FEED_LAG_ALLOWANCE, MAX_ACTIVITY_PER_MEMBER
from discordstuff.jobs.letterboxd.job import PublishInterruptedError
from discordstuff.jobs.letterboxd.models import FilmRatings, SecondOpinion, SeenEntry
from discordstuff.jobs.letterboxd.outcomes import RefreshOutcome, RefreshStatus
from tests.jobs.letterboxd.fakes import T0, discord_id, entry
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


async def test_a_recording_failure_after_a_post_still_counts_that_post(harness, monkeypatch):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1)]

    record_seen = harness.members.record_seen

    async def broken_record_seen(username: str, entries: Sequence[SeenEntry]) -> None:
        # Polling records nothing new here; only recording the post fails.
        if entries:
            raise ConnectionError("database went away")
        await record_seen(username, entries)

    monkeypatch.setattr(harness.members, "record_seen", broken_record_seen)

    with pytest.raises(PublishInterruptedError, match="posted 1 of 1"):
        await harness.poll()
    assert harness.posted() == [[("alex", 1)]]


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

    assert outcome == RefreshOutcome(RefreshStatus.NOT_POSTED, discord_id("alex"))


async def test_a_refresh_that_partly_posts_reports_what_posted_and_dms(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1), entry(2)]
    harness.publisher.fail_after = 1

    outcome = await harness.refresh("alex")

    assert outcome == RefreshOutcome(RefreshStatus.POSTED, discord_id("alex"), posted_count=1)
    assert _titles(harness) == ["Refresh of Letterboxd member 'alex' only partly posted"]


# A Letterboxd-wide outage


async def _follow_four(harness: Harness) -> None:
    for username in ("alex", "bea", "cal", "dee"):
        await harness.follow(username)
    harness.feeds.requested.clear()


async def test_an_outage_dms_once_for_the_site_and_counts_nothing_per_member(harness):
    await _follow_four(harness)
    for username in ("alex", "bea", "cal", "dee"):
        harness.feeds.feeds[username] = FeedUnavailableError("Letterboxd returned HTTP 403")

    for _ in range(5):
        await harness.poll()

    assert harness.feeds.requested == ["alex", "bea", "cal", "dee"] * 5
    assert _titles(harness) == ["Letterboxd is failing for every member"]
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

    assert _titles(harness) == [
        "Letterboxd is failing for every member",
        "Letterboxd feeds are working again",
    ]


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


async def test_the_decorator_dresses_activity_before_posting_without_changing_dedupe():
    harness = Harness(decorator=MarkingDecorator())
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1)]

    await harness.poll()
    await harness.poll()

    [[activity]] = harness.publisher.posts
    assert activity.second_opinion is not None
    assert harness.members.seen["alex"] == {1: False}


class SlowDecorator:
    async def add_to(self, activities):
        await asyncio.sleep(3600)
        return activities


class RateLimitedDecorator:
    async def add_to(self, activities):
        raise RateLimitedError(retry_after_seconds=120)


class CountingDecorator(MarkingDecorator):
    def __init__(self) -> None:
        self.calls = 0

    async def add_to(self, activities):
        self.calls += 1
        return await super().add_to(activities)


async def test_slow_second_opinions_are_dropped_so_the_activity_still_posts(monkeypatch):
    monkeypatch.setattr(posting, "DECORATION_DEADLINE_SECONDS", 0.01)
    harness = Harness(decorator=SlowDecorator())
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1)]

    await harness.poll()

    [[activity]] = harness.publisher.posts
    assert activity.second_opinion is None


async def test_a_429_from_second_opinions_backs_the_whole_job_off_and_still_posts():
    harness = Harness(decorator=RateLimitedDecorator())
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1)]
    harness.feeds.requested.clear()

    await harness.poll()
    await harness.poll()  # inside the 120s back-off: fetches nothing

    assert harness.posted() == [[("alex", 1)]]
    assert harness.feeds.requested == ["alex"]


async def test_second_opinions_are_skipped_when_the_poll_itself_was_rate_limited():
    decorator = CountingDecorator()
    harness = Harness(decorator=decorator)
    await harness.follow("alex")
    await harness.follow("bea")
    harness.feeds.feeds["alex"] = [entry(1)]
    harness.feeds.feeds["bea"] = RateLimitedError(retry_after_seconds=60)

    await harness.poll()

    assert harness.posted() == [[("alex", 1)]]
    assert decorator.calls == 0


async def test_three_broken_feeds_first_in_line_never_stop_the_others_being_polled(harness):
    for username in ("aaa", "bbb", "ccc", "dee"):
        await harness.follow(username)
    for username in ("aaa", "bbb", "ccc"):
        harness.feeds.feeds[username] = FeedUnavailableError("unreadable feed")
    harness.feeds.feeds["dee"] = [entry(1, member_name="Dee")]

    for _ in range(3):
        await harness.poll()

    assert harness.posted() == [[("dee", 1)]]
    assert _titles(harness) == [
        "Letterboxd feed for 'aaa' keeps failing",
        "Letterboxd feed for 'bbb' keeps failing",
        "Letterboxd feed for 'ccc' keeps failing",
    ]


async def test_a_404_means_letterboxd_answered_so_it_is_not_an_outage(harness):
    await _follow_four(harness)
    harness.feeds.feeds["alex"] = MemberNotFoundError("404")
    for username in ("bea", "cal", "dee"):
        harness.feeds.feeds[username] = FeedUnavailableError("HTTP 503")

    await harness.poll()

    failures = {m.username: m.consecutive_failures for m in await harness.members.list_all()}
    assert failures == {"alex": 0, "bea": 1, "cal": 1, "dee": 1}
    assert "Letterboxd is failing for every member" not in _titles(harness)


async def test_a_successful_refresh_ends_an_outage(harness):
    await _follow_four(harness)
    for username in ("alex", "bea", "cal", "dee"):
        harness.feeds.feeds[username] = FeedUnavailableError("timeout")
    for _ in range(3):
        await harness.poll()

    harness.feeds.feeds["alex"] = []
    await harness.refresh("alex")

    assert _titles(harness)[-1] == "Letterboxd feeds are working again"
