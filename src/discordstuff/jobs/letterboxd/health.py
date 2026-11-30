import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Protocol

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import LetterboxdFeedError
from discordstuff.jobs.letterboxd.models import FollowedMember
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# Consecutive failed polls of one feed before its failure is DMed. Also the
# number of consecutive outage cycles before the outage is DMed.
FAILURES_BEFORE_ALERT = 3


class HealthStore(Protocol):
    async def save_health(self, member: FollowedMember) -> None: ...


class MemberHealth:
    """The failure rules (spec section 6): which feed failures are DMed to
    ALERT_LIST, and when. State lives on the member, so a restart doesn't re-send
    a DM."""

    def __init__(self, store: HealthStore, clock: Callable[[], datetime]):
        self._store = store
        self._clock = clock

    async def flag_not_found(self, member: FollowedMember, notifier: Notifier) -> None:
        """DMs once and flags the member. Polling carries on, so the flag clears
        on its own if the feed comes back."""
        if member.is_flagged:
            return
        logger.warning("Letterboxd member %r not found, flagging", member.username)
        await self._store.save_health(replace(member, flagged_at=self._clock()))
        await notifier.send_error(
            Notification(
                title=f"Letterboxd member '{member.username}' not found",
                body="Their feed returned 404, so they may have been renamed or deleted. "
                "Still polling; unfollow them if they're gone for good.",
            )
        )

    async def count_failure(
        self, member: FollowedMember, exc: LetterboxdFeedError, notifier: Notifier
    ) -> None:
        """Adds to a scheduled poll's consecutive failures, DMing once when they
        reach the threshold."""
        failures = member.consecutive_failures + 1
        should_alert = failures >= FAILURES_BEFORE_ALERT and not member.failure_alerted
        logger.warning(
            "Letterboxd feed for %r failed (%d in a row): %s", member.username, failures, exc
        )
        await self._store.save_health(
            replace(
                member,
                consecutive_failures=failures,
                failure_alerted=member.failure_alerted or should_alert,
            )
        )
        if should_alert:
            await notifier.send_error(
                Notification(
                    title=f"Letterboxd feed for '{member.username}' keeps failing",
                    body=f"{failures} polls in a row failed. Latest: {describe_exception(exc)}",
                )
            )

    async def report_refresh_failure(
        self, member: FollowedMember, exc: LetterboxdFeedError, notifier: Notifier
    ) -> None:
        """A failed refresh DMs at once, unless this failure was already alerted,
        and doesn't add to the consecutive count. It's recorded as alerted, so
        repeated refreshes don't repeat the DM and recovery sends one."""
        logger.warning("Refresh of Letterboxd member %r failed: %s", member.username, exc)
        if member.failure_alerted:
            return
        await self._store.save_health(replace(member, failure_alerted=True))
        await notifier.send_error(
            Notification(
                title=f"Refresh of Letterboxd member '{member.username}' failed",
                body=describe_exception(exc),
            )
        )

    async def mark_healthy(self, member: FollowedMember, notifier: Notifier) -> None:
        """Clears the flag and failure count after a successful fetch, sending
        the recovery DM if a failure DM went out."""
        healthy = replace(member, flagged_at=None, consecutive_failures=0, failure_alerted=False)
        if healthy == member:
            return
        await self._store.save_health(healthy)
        if member.is_flagged:
            logger.info("Letterboxd member %r found again, clearing the flag", member.username)
        if member.failure_alerted:
            logger.info("Letterboxd feed for %r recovered", member.username)
            await notifier.send_error(
                Notification(
                    title=f"Letterboxd feed for '{member.username}' is working again",
                    body="Fetching succeeded after the failures reported earlier.",
                )
            )


class LetterboxdOutage:
    """Letterboxd failing for everyone at once (down, blocking the bot, or a
    format change that breaks every feed), as opposed to one member's feed
    failing. Reported once for the whole site, so
    10 members don't send 10 DMs. Held in memory: after a restart mid-outage the
    DM can repeat once, and a recovery DM owed from before it is dropped."""

    def __init__(self) -> None:
        self._failed_cycles = 0
        self._alerted = False

    async def record_failed_cycle(self, exc: LetterboxdFeedError, notifier: Notifier) -> None:
        self._failed_cycles += 1
        logger.warning(
            "Letterboxd failed for every member (%d cycles in a row): %s",
            self._failed_cycles,
            exc,
        )
        if self._failed_cycles < FAILURES_BEFORE_ALERT or self._alerted:
            return
        self._alerted = True
        await notifier.send_error(
            Notification(
                title="Letterboxd is failing for every member",
                body=f"{self._failed_cycles} polls in a row couldn't read any member's feed. "
                f"Latest: {describe_exception(exc)}",
            )
        )

    async def record_reachable(self, notifier: Notifier) -> None:
        was_alerted = self._alerted
        self._failed_cycles = 0
        self._alerted = False
        if was_alerted:
            logger.info("Letterboxd feeds are working again")
            await notifier.send_error(
                Notification(
                    title="Letterboxd feeds are working again",
                    body="Feeds are reading again after the outage reported earlier.",
                )
            )
