import asyncio
import logging
import random
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Protocol

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import (
    LetterboxdFeedError,
    MemberNotFoundError,
    RateLimitedError,
)
from discordstuff.jobs.letterboxd.dedupe import classify
from discordstuff.jobs.letterboxd.health import MemberHealth
from discordstuff.jobs.letterboxd.models import Activity, FeedEntry, FollowedMember, SeenEntry
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)
from discordstuff.jobs.letterboxd.rate_limits import RateLimits
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# Also Discord's cap on autocomplete choices, so every member can be offered.
MAX_FOLLOWED_MEMBERS = 25
# Letterboxd usernames are letters, digits and underscores, matched lowercase.
USERNAME_PATTERN = re.compile(r"[a-z0-9_]{1,30}")
MIN_JITTER_SECONDS, MAX_JITTER_SECONDS = 2.0, 5.0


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
    async def list_seen(self, username: str) -> dict[int, bool]: ...
    async def record_seen(self, username: str, entries: Sequence[SeenEntry]) -> None: ...


class ActivityPublisher(Protocol):
    async def publish(self, activities: Sequence[Activity]) -> None:
        """Posts every Activity, or raises. Nothing is recorded as seen until
        this returns."""
        ...


def _seen(entry: FeedEntry) -> SeenEntry:
    return SeenEntry(entry_id=entry.entry_id, reviewed=entry.reviewed)


# A member's Activity from one fetch, waiting to be posted then recorded.
_Found = tuple[str, tuple[FeedEntry, ...]]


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
    ):
        self._client = client
        self._members = members
        self._publisher = publisher
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._health = MemberHealth(members, clock)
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
            found: list[_Found] = []
            for index, member in enumerate(await self._members.list_all()):
                if index:
                    # Spaced out so a cycle doesn't hit Letterboxd in a burst.
                    await self._sleep(self._jitter())
                try:
                    entries = await self._client.fetch_feed(member.username)
                except RateLimitedError as exc:
                    # Members not fetched yet don't count as failed: the first
                    # cycle after the wait picks them up.
                    self._limits.back_off(exc.retry_after_seconds)
                    break
                except MemberNotFoundError:
                    await self._health.flag_not_found(member, notifier)
                    continue
                except LetterboxdFeedError as exc:
                    await self._health.count_failure(member, exc, notifier)
                    continue
                found.append(await self._take_in(member, entries, notifier))
            posted = await self._publish_and_record(found)
        logger.info("Polled %d Letterboxd members, posted %d Activity", len(found), posted)

    async def refresh(self, raw_username: str, notifier: Notifier) -> RefreshOutcome:
        """Polls one member now, through the same dedupe and posting as a
        scheduled poll, so what it finds isn't posted again later."""
        username = normalise_username(raw_username)
        async with self._lock:
            member = await self._members.get(username)
            if member is None:
                return RefreshOutcome(RefreshStatus.NOT_FOLLOWED, username)
            rejection = self._refresh_rejection(username)
            if rejection:
                return rejection
            self._limits.record_refresh_request()
            try:
                entries = await self._client.fetch_feed(username)
            except RateLimitedError as exc:
                self._limits.back_off(exc.retry_after_seconds)
                return RefreshOutcome(
                    RefreshStatus.BACKING_OFF, username, retry_in_seconds=exc.retry_after_seconds
                )
            except MemberNotFoundError:
                await self._health.flag_not_found(member, notifier)
                return RefreshOutcome(RefreshStatus.FAILED, username)
            except LetterboxdFeedError as exc:
                await self._health.report_refresh_failure(member, exc, notifier)
                return RefreshOutcome(RefreshStatus.FAILED, username)
            found = await self._take_in(member, entries, notifier)
            try:
                posted = await self._publish_and_record([found])
            except Exception as exc:
                # A scheduled poll's failure reaches ALERT_LIST through the
                # scheduler, but a command's doesn't, so DM it here. Re-raised
                # so the command still gets its generic private reply.
                await notifier.send_error(
                    Notification(
                        title=f"Refresh of Letterboxd member '{username}' couldn't post",
                        body=describe_exception(exc),
                    )
                )
                raise
        if posted:
            return RefreshOutcome(RefreshStatus.POSTED, username, posted_count=posted)
        return RefreshOutcome(RefreshStatus.NOTHING_NEW, username)

    async def follow(self, raw_username: str) -> FollowOutcome:
        """Validates, fetches and seeds a new Followed member. Seeding records
        every current Diary entry as seen, so nothing notifies."""
        username = normalise_username(raw_username)
        rejection = await self._follow_rejection(username)
        if rejection:
            return rejection
        # Taken before the fetch, so a Diary entry added while it's in flight is
        # newer than seeded_at and still notifies.
        seeded_at = self._clock()
        try:
            entries = await self._client.fetch_feed(username)
        except RateLimitedError as exc:
            self._limits.back_off(exc.retry_after_seconds)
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
            member = FollowedMember(username=username, seeded_at=seeded_at)
            if not await self._members.add_seeded(member, [_seen(entry) for entry in entries]):
                return FollowOutcome(FollowStatus.ALREADY_FOLLOWED, username)
        logger.info("Followed Letterboxd member %r, seeded %d entries", username, len(entries))
        display_name = entries[0].member_name if entries else username
        return FollowOutcome(FollowStatus.FOLLOWED, username, display_name=display_name)

    async def unfollow(self, raw_username: str) -> bool:
        """Deletes the member and their seen entries, so following again
        re-seeds. False if they weren't followed."""
        async with self._lock:
            removed = await self._members.remove(normalise_username(raw_username))
        if removed:
            logger.info("Unfollowed Letterboxd member %r", normalise_username(raw_username))
        return removed

    async def followed_members(self) -> list[FollowedMember]:
        return await self._members.list_all()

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

    def _refresh_rejection(self, username: str) -> RefreshOutcome | None:
        wait = self._limits.backoff_remaining_seconds()
        if wait:
            return RefreshOutcome(RefreshStatus.BACKING_OFF, username, retry_in_seconds=wait)
        wait = self._limits.refresh_wait_seconds()
        if wait:
            return RefreshOutcome(RefreshStatus.TOO_MANY_REFRESHES, username, retry_in_seconds=wait)
        return None

    async def _take_in(
        self, member: FollowedMember, entries: list[FeedEntry], notifier: Notifier
    ) -> _Found:
        """Handles a successful fetch: clears any failure state, records what
        never notifies, and returns the Activity to post."""
        await self._health.mark_healthy(member, notifier)
        seen = await self._members.list_seen(member.username)
        classification = classify(entries, seen, member.seeded_at)
        await self._members.record_seen(member.username, classification.record_silently)
        return member.username, classification.activity

    async def _publish_and_record(self, found: list[_Found]) -> int:
        """Posts everything found together, then records it as seen. A failed
        post records nothing, so it all retries next time."""
        activities = [Activity(username, entry) for username, entries in found for entry in entries]
        if not activities:
            return 0
        await self._publisher.publish(activities)
        for username, entries in found:
            await self._members.record_seen(username, [_seen(entry) for entry in entries])
        return len(activities)
