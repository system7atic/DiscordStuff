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
from discordstuff.jobs.letterboxd.rate_limits import RateLimits, RefusalReason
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
    async def get_by_discord_user(self, discord_user_id: int) -> FollowedMember | None: ...
    async def add_seeded(self, member: FollowedMember, entries: Sequence[SeenEntry]) -> bool: ...
    async def remove(self, discord_user_id: int) -> str | None: ...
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
        limits: RateLimits | None = None,
    ):
        """Pass `limits` to share them with anything else that requests
        Letterboxd pages, so a 429 from any of them backs them all off."""
        self._client = client
        self._members = members
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._health = MemberHealth(members, clock)
        self._outage = LetterboxdOutage()
        self._limits = limits or RateLimits(clock)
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

    async def refresh(self, discord_user_id: int, notifier: Notifier) -> RefreshOutcome:
        """Polls the member linked to the Discord user now, through the same
        dedupe and posting as a scheduled poll, so what it finds isn't posted
        again later."""
        async with self._lock:
            outcome = await self._refresh_locked(discord_user_id, notifier)
        logger.info(
            "Refresh of the Letterboxd member linked to Discord user %s: %s",
            discord_user_id,
            outcome.status.name,
        )
        return outcome

    async def follow(self, raw_username: str, discord_user_id: int) -> FollowOutcome:
        """Validates, fetches and seeds a new Followed member, linked to the
        Discord user. Seeding records every current Diary entry as seen, so
        nothing notifies."""
        username = normalise_username(raw_username)
        outcome = await self._try_follow(username, discord_user_id)
        if outcome.status is not FollowStatus.FOLLOWED:
            logger.info(
                "Didn't follow Letterboxd member %r for Discord user %s: %s",
                username,
                discord_user_id,
                outcome.status.name,
            )
        return outcome

    async def _try_follow(self, username: str, discord_user_id: int) -> FollowOutcome:
        rejection = await self._follow_rejection(username, discord_user_id)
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
                FollowStatus.BACKING_OFF,
                username,
                discord_user_id,
                retry_in_seconds=exc.retry_after_seconds,
            )
        except MemberNotFoundError:
            return FollowOutcome(FollowStatus.NOT_FOUND, username, discord_user_id)
        except LetterboxdFeedError as exc:
            logger.warning("Couldn't fetch Letterboxd feed to follow %r: %s", username, exc)
            return FollowOutcome(FollowStatus.UNAVAILABLE, username, discord_user_id)

        async with self._lock:
            # Checked again: another follow may have finished during the fetch.
            rejection = await self._link_rejection(username, discord_user_id)
            if rejection:
                return rejection
            member = FollowedMember(
                username=username,
                discord_user_id=discord_user_id,
                seeded_at=seeded_at,
                checked_at=seeded_at,
            )
            if not await self._members.add_seeded(member, [entry.as_seen() for entry in entries]):
                # Only reachable if another process stored a clashing follow
                # since the check above: work out which half clashed.
                return await self._link_rejection(username, discord_user_id) or FollowOutcome(
                    FollowStatus.ALREADY_FOLLOWED, username, discord_user_id
                )
        logger.info(
            "Followed Letterboxd member %r for Discord user %s, seeded %d entries",
            username,
            discord_user_id,
            len(entries),
        )
        display_name = entries[0].member_name if entries else username
        return FollowOutcome(
            FollowStatus.FOLLOWED, username, discord_user_id, display_name=display_name
        )

    async def unfollow(self, discord_user_id: int) -> str | None:
        """Deletes the member linked to the Discord user, and their seen
        entries, so following again re-seeds. Returns the unfollowed username,
        or None if the Discord user wasn't linked."""
        async with self._lock:
            username = await self._members.remove(discord_user_id)
        if username:
            logger.info(
                "Unfollowed Letterboxd member %r (Discord user %s)", username, discord_user_id
            )
        return username

    async def member_for(self, discord_user_id: int) -> FollowedMember | None:
        """The Followed member linked to the Discord user, if any."""
        return await self._members.get_by_discord_user(discord_user_id)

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

    async def _refresh_locked(self, discord_user_id: int, notifier: Notifier) -> RefreshOutcome:
        member = await self._members.get_by_discord_user(discord_user_id)
        if member is None:
            return RefreshOutcome(RefreshStatus.NOT_LINKED, discord_user_id)
        rejection = self._refresh_rejection(discord_user_id)
        if rejection:
            return rejection
        self._limits.record_lookup()
        fetched_at = self._clock()
        try:
            entries = await self._fetch(member.username)
        except RateLimitedError as exc:
            return RefreshOutcome(
                RefreshStatus.BACKING_OFF,
                discord_user_id,
                retry_in_seconds=exc.retry_after_seconds,
            )
        except MemberNotFoundError:
            await self._health.flag_not_found(member, notifier)
            return RefreshOutcome(RefreshStatus.FAILED, discord_user_id)
        except LetterboxdFeedError as exc:
            await self._health.report_refresh_failure(member, exc, notifier)
            return RefreshOutcome(RefreshStatus.FAILED, discord_user_id)
        await self._outage.record_reachable(notifier)
        fetched = await self._take_in(member, entries, fetched_at, notifier)
        summary = await self._publish_refresh(fetched, notifier)
        if summary.posted:
            return RefreshOutcome(
                RefreshStatus.POSTED, discord_user_id, posted_count=summary.posted
            )
        if summary.rejected:
            return RefreshOutcome(RefreshStatus.NOT_POSTED, discord_user_id)
        return RefreshOutcome(RefreshStatus.NOTHING_NEW, discord_user_id)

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

    def _refresh_rejection(self, discord_user_id: int) -> RefreshOutcome | None:
        refusal = self._limits.lookup_refusal()
        if refusal is None:
            return None
        status = (
            RefreshStatus.BACKING_OFF
            if refusal.reason is RefusalReason.BACKING_OFF
            else RefreshStatus.TOO_MANY_LOOKUPS
        )
        return RefreshOutcome(status, discord_user_id, retry_in_seconds=refusal.retry_in_seconds)

    async def _follow_rejection(self, username: str, discord_user_id: int) -> FollowOutcome | None:
        if not is_valid_username(username):
            return FollowOutcome(FollowStatus.INVALID_USERNAME, username, discord_user_id)
        rejection = await self._link_rejection(username, discord_user_id)
        if rejection:
            return rejection
        wait = self._limits.backoff_remaining_seconds()
        if wait:
            return FollowOutcome(
                FollowStatus.BACKING_OFF, username, discord_user_id, retry_in_seconds=wait
            )
        return None

    async def _link_rejection(self, username: str, discord_user_id: int) -> FollowOutcome | None:
        """Why the username can't be followed for the Discord user, given who's
        already followed, if it can't."""
        if await self._members.get(username) is not None:
            return FollowOutcome(FollowStatus.ALREADY_FOLLOWED, username, discord_user_id)
        linked = await self._members.get_by_discord_user(discord_user_id)
        if linked is not None:
            return FollowOutcome(
                FollowStatus.DISCORD_USER_TAKEN,
                username,
                discord_user_id,
                linked_username=linked.username,
            )
        if len(await self._members.list_all()) >= MAX_FOLLOWED_MEMBERS:
            return FollowOutcome(FollowStatus.TOO_MANY_MEMBERS, username, discord_user_id)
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
        return FetchedMember(
            member.username, member.discord_user_id, fetched_at, classification.activity
        )
