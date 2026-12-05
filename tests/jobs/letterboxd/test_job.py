from dataclasses import replace
from datetime import timedelta

import pytest

from discordstuff.jobs.letterboxd.client import (
    FeedUnavailableError,
    MemberNotFoundError,
    RateLimitedError,
)
from discordstuff.jobs.letterboxd.job import LetterboxdJob, PublishInterruptedError
from discordstuff.jobs.letterboxd.models import Activity
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)
from tests.jobs.letterboxd.fakes import (
    T0,
    FakeClock,
    FakeFeeds,
    InMemoryMembers,
    RecordingNotifier,
    RecordingPublisher,
    discord_id,
    entry,
    no_sleep,
)

BEFORE_SEED = T0 - timedelta(days=3)
AFTER_SEED = T0 + timedelta(hours=1)


class Harness:
    def __init__(self, decorator=None) -> None:
        self.clock = FakeClock()
        self.feeds = FakeFeeds()
        self.members = InMemoryMembers()
        self.publisher = RecordingPublisher()
        self.notifier = RecordingNotifier()
        self.job = LetterboxdJob(
            client=self.feeds,
            members=self.members,
            publisher=self.publisher,
            clock=self.clock,
            sleep=no_sleep,
            jitter=lambda: 0,
            decorator=decorator,
        )

    async def follow(self, username: str, *entries) -> None:
        self.feeds.feeds[username] = list(entries)
        await self.job.follow(username, discord_id(username))

    async def follow_raw(self, raw_username: str) -> FollowOutcome:
        """Follows as typed, linked to the Discord user the tests give that
        member."""
        return await self.job.follow(raw_username, discord_id(raw_username.strip().lower()))

    async def poll(self) -> None:
        await self.job.run(self.notifier)

    async def refresh(self, username: str) -> RefreshOutcome:
        """Refreshes by the Discord user linked to the member."""
        return await self.job.refresh(discord_id(username), self.notifier)

    def posted(self) -> list[list[tuple[str, int]]]:
        return [[(a.username, a.entry.entry_id) for a in post] for post in self.publisher.posts]


@pytest.fixture
def harness() -> Harness:
    return Harness()


async def test_following_is_silent_and_a_later_diary_entry_posts_once(harness):
    await harness.follow("alex", entry(1, published_at=BEFORE_SEED))
    await harness.poll()
    assert harness.posted() == []

    harness.feeds.feeds["alex"] = [
        entry(2, published_at=AFTER_SEED),
        entry(1, published_at=BEFORE_SEED),
    ]
    await harness.poll()
    await harness.poll()

    assert harness.posted() == [[("alex", 2)]]
    assert isinstance(harness.publisher.posts[0][0], Activity)


async def test_an_old_entry_sliding_back_into_the_feed_is_recorded_silently(harness):
    await harness.follow("alex", entry(2, published_at=BEFORE_SEED))

    harness.feeds.feeds["alex"] = [
        entry(2, published_at=BEFORE_SEED),
        entry(1, published_at=BEFORE_SEED),
    ]
    await harness.poll()
    assert harness.posted() == []
    # Gaining a review later is still Activity, so it must have been recorded.
    harness.feeds.feeds["alex"] = [entry(1, reviewed=True, published_at=BEFORE_SEED)]
    await harness.poll()

    assert harness.posted() == [[("alex", 1)]]


async def test_removing_a_review_is_silent_and_re_adding_it_posts_again(harness):
    await harness.follow("alex", entry(1, reviewed=True, published_at=BEFORE_SEED))

    harness.feeds.feeds["alex"] = [entry(1, reviewed=False, published_at=BEFORE_SEED)]
    await harness.poll()
    assert harness.posted() == []

    harness.feeds.feeds["alex"] = [entry(1, reviewed=True, published_at=BEFORE_SEED)]
    await harness.poll()
    assert harness.posted() == [[("alex", 1)]]


async def test_a_member_with_an_empty_feed_still_gets_their_first_diary_entry_posted(harness):
    await harness.follow("alex")

    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]
    await harness.poll()

    assert harness.posted() == [[("alex", 1)]]


async def test_nothing_is_recorded_when_the_post_fails_so_it_retries(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]
    harness.publisher.fail_with = RuntimeError("Discord is down")

    with pytest.raises(PublishInterruptedError, match="posted 0 of 1"):
        await harness.poll()
    harness.publisher.fail_with = None
    await harness.poll()

    assert harness.posted() == [[("alex", 1)]]


async def test_a_missing_member_is_flagged_with_one_dm_and_still_polled(harness):
    await harness.follow("alex")
    await harness.follow("sam")
    harness.feeds.feeds["alex"] = MemberNotFoundError("Letterboxd returned 404")
    harness.feeds.feeds["sam"] = [entry(1, published_at=AFTER_SEED, member_name="Sam")]

    await harness.poll()
    await harness.poll()

    assert [alert.title for alert in harness.notifier.errors] == [
        "Letterboxd member 'alex' not found"
    ]
    assert (await harness.members.get("alex")).is_flagged
    assert harness.feeds.requested.count("alex") == 3  # follow + both polls
    assert harness.posted() == [[("sam", 1)]]


async def test_a_flag_clears_when_the_feed_returns_and_gap_entries_post(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = MemberNotFoundError("Letterboxd returned 404")
    await harness.poll()

    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]
    await harness.poll()

    assert not (await harness.members.get("alex")).is_flagged
    assert harness.posted() == [[("alex", 1)]]


async def test_consecutive_failures_dm_once_at_three_and_once_on_recovery(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = FeedUnavailableError("Letterboxd returned HTTP 503")

    for _ in range(2):
        await harness.poll()
    assert harness.notifier.errors == []

    for _ in range(3):
        await harness.poll()
    assert [alert.title for alert in harness.notifier.errors] == [
        "Letterboxd feed for 'alex' keeps failing"
    ]
    assert "HTTP 503" in harness.notifier.errors[0].body

    harness.feeds.feeds["alex"] = []
    await harness.poll()
    await harness.poll()
    assert [alert.title for alert in harness.notifier.errors][1:] == [
        "Letterboxd feed for 'alex' is working again"
    ]


async def test_a_recovery_before_three_failures_sends_no_dm_and_resets_the_count(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = FeedUnavailableError("timeout")
    await harness.poll()
    await harness.poll()
    harness.feeds.feeds["alex"] = []
    await harness.poll()
    harness.feeds.feeds["alex"] = FeedUnavailableError("timeout")
    await harness.poll()
    await harness.poll()

    assert harness.notifier.errors == []


async def test_a_429_stops_the_cycle_and_polls_wait_out_the_retry_after(harness):
    for username in ("alex", "bea", "cal"):
        await harness.follow(username)
    harness.feeds.feeds["bea"] = RateLimitedError(retry_after_seconds=600)
    harness.feeds.requested.clear()

    await harness.poll()
    assert harness.feeds.requested == ["alex", "bea"]
    assert (await harness.members.get("cal")).consecutive_failures == 0
    assert (await harness.members.get("bea")).consecutive_failures == 0

    harness.feeds.feeds["bea"] = []
    harness.clock.advance(599)
    await harness.poll()
    assert harness.feeds.requested == ["alex", "bea"]

    harness.clock.advance(2)
    await harness.poll()
    assert harness.feeds.requested == ["alex", "bea", "alex", "bea", "cal"]


async def test_follow_normalises_the_username_and_reports_the_display_name(harness):
    harness.feeds.feeds["alex"] = [entry(1, member_name="Alex Example")]

    outcome = await harness.follow_raw("  Alex ")

    assert outcome == FollowOutcome(
        FollowStatus.FOLLOWED, "alex", discord_id("alex"), display_name="Alex Example"
    )
    assert (await harness.members.get("alex")).seeded_at == T0


async def test_following_a_member_with_no_entries_uses_their_username(harness):
    harness.feeds.feeds["alex"] = []

    outcome = await harness.follow_raw("alex")

    assert outcome.display_name == "alex"


@pytest.mark.parametrize("raw", ["", "alex example", "letterboxd.com/alex", "al/ex", "a" * 31])
async def test_follow_rejects_anything_but_a_plain_username_without_fetching(harness, raw):
    outcome = await harness.follow_raw(raw)

    assert outcome.status is FollowStatus.INVALID_USERNAME
    assert harness.feeds.requested == []


async def test_follow_rejects_an_already_followed_member(harness):
    await harness.follow("alex")

    outcome = await harness.follow_raw("ALEX")

    assert outcome.status is FollowStatus.ALREADY_FOLLOWED


async def test_follow_rejects_a_26th_member(harness):
    for index in range(25):
        await harness.follow(f"member{index}")
    harness.feeds.feeds["one_more"] = []

    outcome = await harness.follow_raw("one_more")

    assert outcome.status is FollowStatus.TOO_MANY_MEMBERS
    assert await harness.members.get("one_more") is None


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (MemberNotFoundError("404"), FollowStatus.NOT_FOUND),
        (FeedUnavailableError("HTTP 503"), FollowStatus.UNAVAILABLE),
        (RateLimitedError(retry_after_seconds=90), FollowStatus.BACKING_OFF),
    ],
    ids=["404", "unavailable", "429"],
)
async def test_a_failed_follow_fetch_stores_nothing(harness, error, status):
    harness.feeds.feeds["alex"] = error

    outcome = await harness.follow_raw("alex")

    assert outcome.status is status
    assert await harness.members.get("alex") is None


async def test_follow_is_refused_while_backing_off(harness):
    harness.feeds.feeds["alex"] = RateLimitedError(retry_after_seconds=90)
    await harness.follow_raw("alex")
    harness.feeds.feeds["alex"] = []
    harness.clock.advance(30)

    outcome = await harness.follow_raw("alex")

    assert outcome == FollowOutcome(
        FollowStatus.BACKING_OFF, "alex", discord_id("alex"), retry_in_seconds=60
    )
    assert harness.feeds.requested == ["alex"]


async def test_refresh_posts_new_activity_like_a_poll_and_it_is_not_reposted(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [
        entry(2, published_at=AFTER_SEED),
        entry(1, published_at=AFTER_SEED),
    ]

    outcome = await harness.refresh("alex")
    await harness.poll()

    assert outcome == RefreshOutcome(RefreshStatus.POSTED, discord_id("alex"), posted_count=2)
    assert harness.posted() == [[("alex", 2), ("alex", 1)]]


async def test_refresh_with_nothing_new_posts_nothing(harness):
    await harness.follow("alex", entry(1, published_at=BEFORE_SEED))

    outcome = await harness.refresh("alex")

    assert outcome.status is RefreshStatus.NOTHING_NEW
    assert harness.posted() == []


async def test_refresh_of_an_unfollowed_member_fetches_nothing(harness):
    outcome = await harness.refresh("nobody")

    assert outcome.status is RefreshStatus.NOT_LINKED
    assert harness.feeds.requested == []


async def test_a_failed_refresh_dms_at_once_without_adding_to_the_failure_count(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = FeedUnavailableError("Letterboxd returned HTTP 503")

    outcome = await harness.refresh("alex")

    assert outcome.status is RefreshStatus.FAILED
    [alert] = harness.notifier.errors
    assert alert.title == "Refresh of Letterboxd member 'alex' failed"
    assert "HTTP 503" in alert.body
    assert (await harness.members.get("alex")).consecutive_failures == 0


async def test_a_failed_refresh_does_not_dm_a_failure_already_alerted(harness):
    await harness.follow("alex")
    harness.members.put("alex", consecutive_failures=3, failure_alerted=True)
    harness.feeds.feeds["alex"] = FeedUnavailableError("HTTP 503")

    await harness.refresh("alex")

    assert harness.notifier.errors == []


async def test_a_refresh_404_flags_the_member_with_one_dm(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = MemberNotFoundError("404")

    first = await harness.refresh("alex")
    harness.clock.advance(60)
    await harness.refresh("alex")
    await harness.poll()

    assert first.status is RefreshStatus.FAILED
    assert (await harness.members.get("alex")).is_flagged
    assert [alert.title for alert in harness.notifier.errors] == [
        "Letterboxd member 'alex' not found"
    ]


async def test_a_successful_refresh_clears_failures_and_sends_the_recovery_dm(harness):
    await harness.follow("alex")
    harness.members.put("alex", consecutive_failures=4, failure_alerted=True)

    await harness.refresh("alex")

    member = await harness.members.get("alex")
    assert (member.consecutive_failures, member.failure_alerted) == (0, False)
    assert [alert.title for alert in harness.notifier.errors] == [
        "Letterboxd feed for 'alex' is working again"
    ]


async def test_a_refresh_429_backs_off_refreshes_and_polls(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = RateLimitedError(retry_after_seconds=120)
    harness.feeds.requested.clear()

    first = await harness.refresh("alex")
    harness.clock.advance(20)
    second = await harness.refresh("alex")
    await harness.poll()

    assert first == RefreshOutcome(
        RefreshStatus.BACKING_OFF, discord_id("alex"), retry_in_seconds=120
    )
    assert second == RefreshOutcome(
        RefreshStatus.BACKING_OFF, discord_id("alex"), retry_in_seconds=100
    )
    assert harness.feeds.requested == ["alex"]


async def test_refresh_is_capped_at_a_hundred_feed_requests_per_rolling_minute(harness):
    await harness.follow("alex")
    await harness.follow("bea")
    harness.feeds.feeds["bea"] = FeedUnavailableError("HTTP 503")

    for index in range(100):
        # Failed refreshes count; rejected ones (not followed) don't.
        await harness.refresh("bea" if index % 2 else "alex")
        await harness.refresh("nobody")
        harness.clock.advance(0.5)
    capped = await harness.refresh("alex")
    harness.clock.advance(10)  # the first refresh, at T0, is now 60s old

    allowed = await harness.refresh("alex")

    assert capped == RefreshOutcome(
        RefreshStatus.TOO_MANY_REFRESHES, discord_id("alex"), retry_in_seconds=10
    )
    assert allowed.status is RefreshStatus.NOTHING_NEW


async def test_unfollowing_and_following_again_re_seeds_silently(harness):
    await harness.follow("alex")
    assert await harness.job.unfollow(discord_id("alex")) == "alex"
    assert await harness.job.unfollow(discord_id("alex")) is None

    harness.clock.advance(3600)
    await harness.follow("alex", entry(1, published_at=AFTER_SEED))
    await harness.poll()

    assert harness.posted() == []
    assert [member.username for member in await harness.job.followed_members()] == ["alex"]


async def test_repeated_failed_refreshes_dm_once_then_send_a_recovery_dm(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = FeedUnavailableError("Letterboxd returned HTTP 503")

    for _ in range(3):
        await harness.refresh("alex")
    harness.feeds.feeds["alex"] = []
    await harness.refresh("alex")

    assert [alert.title for alert in harness.notifier.errors] == [
        "Refresh of Letterboxd member 'alex' failed",
        "Letterboxd feed for 'alex' is working again",
    ]


async def test_a_failed_post_during_refresh_dms_and_still_raises(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]
    harness.publisher.fail_with = RuntimeError("Missing Access")

    with pytest.raises(PublishInterruptedError):
        await harness.refresh("alex")

    [alert] = harness.notifier.errors
    assert alert.title == "Refresh of Letterboxd member 'alex' couldn't post"
    assert "Missing Access" in alert.body


async def test_a_rating_change_on_a_seen_entry_is_silent(harness):
    await harness.follow("alex", entry(1, published_at=BEFORE_SEED))

    harness.feeds.feeds["alex"] = [replace(entry(1, published_at=BEFORE_SEED), rating=1.5)]
    await harness.poll()

    assert harness.posted() == []


# Linking to Discord users


async def test_follow_rejects_a_discord_user_already_linked_to_another_member(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex_alt"] = []

    outcome = await harness.job.follow("alex_alt", discord_id("alex"))

    assert outcome == FollowOutcome(
        FollowStatus.DISCORD_USER_TAKEN, "alex_alt", discord_id("alex"), linked_username="alex"
    )
    assert harness.feeds.requested == ["alex"]
    assert await harness.members.get("alex_alt") is None


async def test_a_followed_member_is_found_by_their_discord_user(harness):
    await harness.follow("alex")

    member = await harness.job.member_for(discord_id("alex"))

    assert member.username == "alex"
    assert member.discord_user_id == discord_id("alex")
    assert await harness.job.member_for(discord_id("nobody")) is None


async def test_posted_activity_carries_the_linked_discord_user(harness):
    await harness.follow("alex")
    harness.feeds.feeds["alex"] = [entry(1, published_at=AFTER_SEED)]

    await harness.poll()

    [[activity]] = harness.publisher.posts
    assert activity.discord_user_id == discord_id("alex")


async def test_unfollowing_frees_the_discord_user_to_link_another_member(harness):
    await harness.follow("alex")
    await harness.job.unfollow(discord_id("alex"))
    harness.feeds.feeds["alex_alt"] = []

    outcome = await harness.job.follow("alex_alt", discord_id("alex"))

    assert outcome.status is FollowStatus.FOLLOWED


async def test_a_follow_beaten_to_the_discord_user_by_another_process_names_the_clash(harness):
    """Another process links the Discord user between the check and the insert,
    so the insert is refused: the reply says which link clashed."""
    harness.feeds.feeds["alex_alt"] = []
    store_seeded = harness.members.add_seeded

    async def clashing_add_seeded(member, entries) -> bool:
        clash = replace(member, username="alex", discord_user_id=member.discord_user_id)
        await store_seeded(clash, [])
        return await store_seeded(member, entries)

    harness.members.add_seeded = clashing_add_seeded

    outcome = await harness.job.follow("alex_alt", discord_id("alex"))

    assert outcome.status is FollowStatus.DISCORD_USER_TAKEN
    assert outcome.linked_username == "alex"
