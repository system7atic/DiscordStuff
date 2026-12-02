import asyncio
import logging
import random
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Protocol

from discordstuff.jobs.letterboxd.client import (
    LetterboxdFeedError,
    MemberNotFoundError,
    RateLimitedError,
)
from discordstuff.jobs.letterboxd.dedupe import MAX_ACTIVITY_PER_MEMBER, classify, new_entry_cutoff
from discordstuff.jobs.letterboxd.health import LetterboxdOutage, MemberHealth
from discordstuff.jobs.letterboxd.models import FeedEntry, FollowedMember, SeenEntry
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)
from discordstuff.jobs.letterboxd.posting import (
    ActivityDecorator,
    ActivityPoster,
    ActivityPublisher,
    FetchedMember,
    PublishInterruptedError,
    PublishSummary,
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
# A cycle where at least this many fetches failed and nothing else answered
# (no feed, no 404) means Letterboxd itself is down or blocking the bot: it's
# reported once for the site rather than counted against every member.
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
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._health = MemberHealth(members, clock)
        self._outage = LetterboxdOutage()
        self._limits = RateLimits(clock)
        self._poster = ActivityPoster(publisher, members, self._limits, decorator)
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
            summary = await self._poster.post(fetched, notifier)
        logger.info(
            "Letterboxd poll posted %d Activity (%d refused by Discord)",
            summary.posted,
            summary.rejected,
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
        outcome = await self._try_follow(username)
        if outcome.status is not FollowStatus.FOLLOWED:
            logger.info("Didn't follow Letterboxd member %r: %s", username, outcome.status.name)
        return outcome

    async def _try_follow(self, username: str) -> FollowOutcome:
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

    async def _poll_members(self, notifier: Notifier) -> list[FetchedMember]:
        """Fetches every member, so one member's broken feed can never stop the
        others being polled. Failures are counted per member afterwards, unless
        the whole cycle failed, which is an outage of Letterboxd itself."""
        fetched: list[FetchedMember] = []
        failed: list[tuple[FollowedMember, LetterboxdFeedError]] = []
        not_found = 0
        members = await self._members.list_all()
        for index, member in enumerate(members):
            if index:
                # Spaced out so a cycle doesn't hit Letterboxd in a burst.
                await self._sleep(self._jitter())
            fetched_at = self._clock()
            try:
                entries = await self._fetch(member.username)
            except RateLimitedError:
                # Members not fetched yet don't count as failed: the first
                # cycle after the wait picks them up.
                logger.warning(
                    "Stopping this Letterboxd poll at %r, %d members left for the next one",
                    member.username,
                    len(members) - index,
                )
                break
            except MemberNotFoundError:
                not_found += 1
                await self._health.flag_not_found(member, notifier)
                continue
            except LetterboxdFeedError as exc:
                failed.append((member, exc))
                continue
            fetched.append(await self._take_in(member, entries, fetched_at, notifier))
        logger.info(
            "Fetched %d of %d Letterboxd members (%d failed, %d not found)",
            len(fetched),
            len(members),
            len(failed),
            not_found,
        )
        await self._settle_failures(fetched, failed, not_found, notifier)
        return fetched

    async def _settle_failures(
        self,
        fetched: list[FetchedMember],
        failed: list[tuple[FollowedMember, LetterboxdFeedError]],
        not_found: int,
        notifier: Notifier,
    ) -> None:
        if fetched:
            await self._outage.record_reachable(notifier)
        if not fetched and not not_found and len(failed) >= FAILURES_FOR_OUTAGE:
            _, latest = failed[-1]
            await self._outage.record_failed_cycle(latest, notifier)
            return
        for member, error in failed:
            await self._health.count_failure(member, error, notifier)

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
        await self._outage.record_reachable(notifier)
        fetched = await self._take_in(member, entries, fetched_at, notifier)
        summary = await self._publish_refresh(fetched, notifier)
        if summary.posted:
            return RefreshOutcome(RefreshStatus.POSTED, username, posted_count=summary.posted)
        if summary.rejected:
            return RefreshOutcome(RefreshStatus.NOT_POSTED, username)
        return RefreshOutcome(RefreshStatus.NOTHING_NEW, username)

    async def _publish_refresh(self, fetched: FetchedMember, notifier: Notifier) -> PublishSummary:
        """A scheduled poll's posting failure reaches ALERT_LIST through the
        scheduler, but a command's doesn't, so it's DMed here."""
        try:
            return await self._poster.post([fetched], notifier)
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
            return PublishSummary(posted=exc.posted)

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
    ) -> FetchedMember:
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
        return FetchedMember(member.username, fetched_at, classification.activity)
