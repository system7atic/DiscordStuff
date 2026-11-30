import asyncio
import logging
import random
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import (
    LetterboxdFeedError,
    MemberNotFoundError,
    RateLimitedError,
)
from discordstuff.jobs.letterboxd.dedupe import MAX_ACTIVITY_PER_MEMBER, classify, new_entry_cutoff
from discordstuff.jobs.letterboxd.health import LetterboxdOutage, MemberHealth
from discordstuff.jobs.letterboxd.models import (
    Activity,
    FeedEntry,
    FollowedMember,
    PostResult,
    SeenEntry,
)
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)
from discordstuff.jobs.letterboxd.rate_limits import RateLimits
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# Keeps a cycle short (one fetch every 2-5 seconds) and the followed list
# readable. Members are free text, so this isn't tied to any Discord limit.
MAX_FOLLOWED_MEMBERS = 25
# Letterboxd usernames are letters, digits and underscores, matched lowercase.
USERNAME_PATTERN = re.compile(r"[a-z0-9_]{1,30}")
MIN_JITTER_SECONDS, MAX_JITTER_SECONDS = 2.0, 5.0
# This many failed fetches before any succeeds in a cycle means Letterboxd itself
# is down or blocking the bot, so the rest of the cycle is skipped and it's
# reported once rather than counted against every member.
FAILURES_FOR_OUTAGE = 3


def random_jitter() -> float:
    # Spacing between requests, not security-sensitive.
    return random.uniform(MIN_JITTER_SECONDS, MAX_JITTER_SECONDS)  # nosec B311


def normalise_username(raw: str) -> str:
    return raw.strip().lower()


def is_valid_username(username: str) -> bool:
    """For an already normalised username."""
    return USERNAME_PATTERN.fullmatch(username) is not None


class FeedSource(Protocol):
    async def fetch_feed(self, username: str) -> list[FeedEntry]: ...


class MemberStore(Protocol):
    async def list_all(self) -> list[FollowedMember]: ...
    async def get(self, username: str) -> FollowedMember | None: ...
    async def add_seeded(self, member: FollowedMember, entries: Sequence[SeenEntry]) -> bool: ...
    async def remove(self, username: str) -> bool: ...
    async def save_health(self, member: FollowedMember) -> None: ...
    async def save_checked(self, username: str, checked_at: datetime) -> None: ...
    async def list_seen(self, username: str) -> dict[int, bool]: ...
    async def record_seen(self, username: str, entries: Sequence[SeenEntry]) -> None: ...


class ActivityPublisher(Protocol):
    def publish(self, activities: Sequence[Activity]) -> AsyncGenerator[PostResult, None]:
        """Posts the Activity, yielding each message's worth once it's posted
        or refused by Discord for good. Raises on any other failure, leaving
        the rest unposted."""
        ...


class ActivityDecorator(Protocol):
    async def add_to(self, activities: Sequence[Activity]) -> list[Activity]:
        """Extras for the cards, such as a second opinion. Must not raise."""
        ...


class PublishInterruptedError(Exception):
    """Posting stopped partway. Whatever was posted is already recorded, and
    the rest retries next time."""

    def __init__(self, posted: int, total: int, cause: Exception):
        super().__init__(
            f"posted {posted} of {total} Letterboxd Activity before failing: "
            f"{describe_exception(cause)}"
        )
        self.posted = posted


@dataclass(frozen=True)
class _Fetched:
    """One member's successful fetch, waiting for its Activity to be posted."""

    username: str
    fetched_at: datetime
    activity: tuple[FeedEntry, ...]


@dataclass(frozen=True)
class _PublishSummary:
    posted: int = 0
    rejected: int = 0


def _activity_line(activity: Activity, rejection: str) -> str:
    entry = activity.entry
    return f"- {activity.username}: {entry.film_title} ({entry.link}) - {rejection}"


class LetterboxdJob:
    """Polls each Followed member's diary feed and posts their Activity. Depends
    on nothing from the Cineplex job: it posts through its own publisher and uses
    the Notifier only for failure DMs."""

    name = "letterboxd"

    def __init__(
        self,
        client: FeedSource,
        members: MemberStore,
        publisher: ActivityPublisher,
        clock: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random_jitter,
        decorator: ActivityDecorator | None = None,
    ):
        self._client = client
        self._members = members
        self._publisher = publisher
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._decorator = decorator
        self._health = MemberHealth(members, clock)
        self._outage = LetterboxdOutage()
        self._limits = RateLimits(clock)
        # Taken by scheduled cycles, refresh, follow and unfollow, so they can't
        # double-ping or record entries for a member being unfollowed.
        self._lock = asyncio.Lock()

    async def run(self, notifier: Notifier) -> None:
        """One scheduled poll of every Followed member. Errors outside a single
        feed (database, Discord) propagate to the scheduler."""
        async with self._lock:
            wait = self._limits.backoff_remaining_seconds()
            if wait:
                logger.info("Skipping Letterboxd poll, rate limited for another %ds", wait)
                return
            fetched = await self._poll_members(notifier)
            summary = await self._publish_and_record(fetched, notifier)
        logger.info(
            "Polled %d Letterboxd members, posted %d Activity", len(fetched), summary.posted
        )

    async def refresh(self, raw_username: str, notifier: Notifier) -> RefreshOutcome:
        """Polls one member now, through the same dedupe and posting as a
        scheduled poll, so what it finds isn't posted again later."""
        username = normalise_username(raw_username)
        async with self._lock:
            outcome = await self._refresh_locked(username, notifier)
        logger.info("Refresh of Letterboxd member %r: %s", username, outcome.status.name)
        return outcome

    async def follow(self, raw_username: str) -> FollowOutcome:
        """Validates, fetches and seeds a new Followed member. Seeding records
        every current Diary entry as seen, so nothing notifies."""
        username = normalise_username(raw_username)
        rejection = await self._follow_rejection(username)
        if rejection:
            return rejection
        # Taken before the fetch, so an entry the fetch misses because it was
        # logged while the request was in flight is newer than seeded_at, and
        # notifies on the next poll.
        seeded_at = self._clock()
        try:
            entries = await self._fetch(username)
        except RateLimitedError as exc:
            return FollowOutcome(
                FollowStatus.BACKING_OFF, username, retry_in_seconds=exc.retry_after_seconds
            )
        except MemberNotFoundError:
            return FollowOutcome(FollowStatus.NOT_FOUND, username)
        except LetterboxdFeedError as exc:
            logger.warning("Couldn't fetch Letterboxd feed to follow %r: %s", username, exc)
            return FollowOutcome(FollowStatus.UNAVAILABLE, username)

        async with self._lock:
            if len(await self._members.list_all()) >= MAX_FOLLOWED_MEMBERS:
                return FollowOutcome(FollowStatus.TOO_MANY_MEMBERS, username)
            member = FollowedMember(username=username, seeded_at=seeded_at, checked_at=seeded_at)
            if not await self._members.add_seeded(member, [entry.as_seen() for entry in entries]):
                return FollowOutcome(FollowStatus.ALREADY_FOLLOWED, username)
        logger.info("Followed Letterboxd member %r, seeded %d entries", username, len(entries))
        display_name = entries[0].member_name if entries else username
        return FollowOutcome(FollowStatus.FOLLOWED, username, display_name=display_name)

    async def unfollow(self, raw_username: str) -> bool:
        """Deletes the member and their seen entries, so following again
        re-seeds. False if they weren't followed."""
        username = normalise_username(raw_username)
        async with self._lock:
            removed = await self._members.remove(username)
        if removed:
            logger.info("Unfollowed Letterboxd member %r", username)
        return removed

    async def is_followed(self, raw_username: str) -> bool:
        return await self._members.get(normalise_username(raw_username)) is not None

    async def followed_members(self) -> list[FollowedMember]:
        return await self._members.list_all()

    async def _fetch(self, username: str) -> list[FeedEntry]:
        """Every 429, whoever asked, starts the shared back-off before it's
        handled."""
        try:
            return await self._client.fetch_feed(username)
        except RateLimitedError as exc:
            self._limits.back_off(exc.retry_after_seconds)
            raise

    async def _poll_members(self, notifier: Notifier) -> list[_Fetched]:
        fetched: list[_Fetched] = []
        failed: list[tuple[FollowedMember, LetterboxdFeedError]] = []
        for index, member in enumerate(await self._members.list_all()):
            if index:
                # Spaced out so a cycle doesn't hit Letterboxd in a burst.
                await self._sleep(self._jitter())
            fetched_at = self._clock()
            try:
                entries = await self._fetch(member.username)
            except RateLimitedError:
                # Members not fetched yet don't count as failed: the first
                # cycle after the wait picks them up.
                break
            except MemberNotFoundError:
                await self._health.flag_not_found(member, notifier)
                continue
            except LetterboxdFeedError as exc:
                failed.append((member, exc))
                if not fetched and len(failed) >= FAILURES_FOR_OUTAGE:
                    await self._outage.record_failed_cycle(exc, notifier)
                    return []
                continue
            fetched.append(await self._take_in(member, entries, fetched_at, notifier))
        if fetched:
            await self._outage.record_reachable(notifier)
        for member, error in failed:
            await self._health.count_failure(member, error, notifier)
        return fetched

    async def _refresh_locked(self, username: str, notifier: Notifier) -> RefreshOutcome:
        member = await self._members.get(username)
        if member is None:
            return RefreshOutcome(RefreshStatus.NOT_FOLLOWED, username)
        rejection = self._refresh_rejection(username)
        if rejection:
            return rejection
        self._limits.record_refresh_request()
        fetched_at = self._clock()
        try:
            entries = await self._fetch(username)
        except RateLimitedError as exc:
            return RefreshOutcome(
                RefreshStatus.BACKING_OFF, username, retry_in_seconds=exc.retry_after_seconds
            )
        except MemberNotFoundError:
            await self._health.flag_not_found(member, notifier)
            return RefreshOutcome(RefreshStatus.FAILED, username)
        except LetterboxdFeedError as exc:
            await self._health.report_refresh_failure(member, exc, notifier)
            return RefreshOutcome(RefreshStatus.FAILED, username)
        fetched = await self._take_in(member, entries, fetched_at, notifier)
        summary = await self._publish_refresh(fetched, notifier)
        if summary.posted:
            return RefreshOutcome(RefreshStatus.POSTED, username, posted_count=summary.posted)
        if summary.rejected:
            return RefreshOutcome(RefreshStatus.NOT_POSTED, username)
        return RefreshOutcome(RefreshStatus.NOTHING_NEW, username)

    async def _publish_refresh(self, fetched: _Fetched, notifier: Notifier) -> _PublishSummary:
        """A scheduled poll's posting failure reaches ALERT_LIST through the
        scheduler, but a command's doesn't, so it's DMed here."""
        try:
            return await self._publish_and_record([fetched], notifier)
        except PublishInterruptedError as exc:
            partly = exc.posted > 0
            await notifier.send_error(
                Notification(
                    title=f"Refresh of Letterboxd member '{fetched.username}' "
                    + ("only partly posted" if partly else "couldn't post"),
                    body=str(exc),
                )
            )
            if not partly:
                raise
            # Some Activity is already in the channel, so the reply says so;
            # the rest retries on the next poll.
            logger.exception("Refresh of %r only partly posted", fetched.username)
            return _PublishSummary(posted=exc.posted)

    def _refresh_rejection(self, username: str) -> RefreshOutcome | None:
        wait = self._limits.backoff_remaining_seconds()
        if wait:
            return RefreshOutcome(RefreshStatus.BACKING_OFF, username, retry_in_seconds=wait)
        wait = self._limits.refresh_wait_seconds()
        if wait:
            return RefreshOutcome(RefreshStatus.TOO_MANY_REFRESHES, username, retry_in_seconds=wait)
        return None

    async def _follow_rejection(self, username: str) -> FollowOutcome | None:
        if not is_valid_username(username):
            return FollowOutcome(FollowStatus.INVALID_USERNAME, username)
        if await self._members.get(username) is not None:
            return FollowOutcome(FollowStatus.ALREADY_FOLLOWED, username)
        if len(await self._members.list_all()) >= MAX_FOLLOWED_MEMBERS:
            return FollowOutcome(FollowStatus.TOO_MANY_MEMBERS, username)
        wait = self._limits.backoff_remaining_seconds()
        if wait:
            return FollowOutcome(FollowStatus.BACKING_OFF, username, retry_in_seconds=wait)
        return None

    async def _take_in(
        self,
        member: FollowedMember,
        entries: list[FeedEntry],
        fetched_at: datetime,
        notifier: Notifier,
    ) -> _Fetched:
        """Handles a successful fetch: clears any failure state, records what
        never notifies, and returns the Activity to post."""
        await self._health.mark_healthy(member, notifier)
        seen = await self._members.list_seen(member.username)
        classification = classify(entries, seen, new_entry_cutoff(member))
        await self._members.record_seen(member.username, classification.record_silently)
        if classification.held_back:
            logger.warning(
                "Letterboxd member %r has %d new Activity at once (a bulk log or import?), "
                "posting the newest %d and recording the rest silently",
                member.username,
                len(classification.activity) + classification.held_back,
                MAX_ACTIVITY_PER_MEMBER,
            )
        return _Fetched(member.username, fetched_at, classification.activity)

    async def _publish_and_record(
        self, fetched: list[_Fetched], notifier: Notifier
    ) -> _PublishSummary:
        """Records each message's Activity as soon as it's done with, so a
        failure partway never re-posts what already went out. Activity Discord
        refuses for good is recorded too, and DMed, so it can't block the job.
        A member's `checked_at` only moves on once all of their Activity is."""
        activities = [Activity(f.username, entry) for f in fetched for entry in f.activity]
        if activities and self._decorator:
            activities = await self._decorator.add_to(activities)
        posted: list[Activity] = []
        rejected: list[PostResult] = []
        try:
            if activities:
                # Closed promptly if recording fails, rather than left to the GC.
                async with aclosing(self._publisher.publish(activities)) as results:
                    async for result in results:
                        await self._record_seen(result.activities)
                        if result.rejection:
                            rejected.append(result)
                        else:
                            posted.extend(result.activities)
        except Exception as exc:
            raise PublishInterruptedError(len(posted), len(activities), exc) from exc
        finally:
            await self._report_rejected(rejected, notifier)
        for member in fetched:
            await self._members.save_checked(member.username, member.fetched_at)
        return _PublishSummary(
            posted=len(posted), rejected=sum(len(r.activities) for r in rejected)
        )

    async def _record_seen(self, activities: Sequence[Activity]) -> None:
        by_member: dict[str, list[SeenEntry]] = {}
        for activity in activities:
            by_member.setdefault(activity.username, []).append(activity.entry.as_seen())
        for username, entries in by_member.items():
            await self._members.record_seen(username, entries)

    async def _report_rejected(self, rejected: list[PostResult], notifier: Notifier) -> None:
        lines = [
            _activity_line(activity, result.rejection or "")
            for result in rejected
            for activity in result.activities
        ]
        if not lines:
            return
        logger.error("Discord refused Letterboxd Activity, skipped it:\n%s", "\n".join(lines))
        await notifier.send_error(
            Notification(
                title=f"Discord refused {len(lines)} Letterboxd post(s), so they were skipped",
                body="\n".join(lines),
            )
        )
