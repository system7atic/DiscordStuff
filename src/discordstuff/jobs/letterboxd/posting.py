"""Posting the Activity a poll or refresh found, and recording it as seen.
Kept apart from polling so each changes for its own reasons."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import RateLimitedError
from discordstuff.jobs.letterboxd.models import Activity, FeedEntry, PostResult, SeenEntry
from discordstuff.jobs.letterboxd.rate_limits import RateLimits
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# The most a cycle waits on card extras (second opinions) before posting
# without them, so a slow site can't hold up every member's Activity.
DECORATION_DEADLINE_SECONDS = 30


class ActivityPublisher(Protocol):
    def publish(self, activities: Sequence[Activity]) -> AsyncGenerator[PostResult, None]:
        """Posts the Activity, yielding each message's worth once it's posted
        or refused by Discord for good. Raises on any other failure, leaving
        the rest unposted."""
        ...


class ActivityDecorator(Protocol):
    async def add_to(self, activities: Sequence[Activity]) -> list[Activity]:
        """Extras for the cards, such as a second opinion. May raise
        RateLimitedError if Letterboxd asks it to slow down."""
        ...


class SeenStore(Protocol):
    async def record_seen(self, username: str, entries: Sequence[SeenEntry]) -> None: ...
    async def save_checked(self, username: str, checked_at: datetime) -> None: ...


class PublishInterruptedError(Exception):
    """Posting stopped partway, and the rest retries next time. Whatever was
    posted is recorded, unless recording is what failed: that message can
    post again next time."""

    def __init__(self, posted: int, total: int, cause: Exception):
        super().__init__(
            f"posted {posted} of {total} Letterboxd Activity before failing: "
            f"{describe_exception(cause)}"
        )
        self.posted = posted


@dataclass(frozen=True)
class FetchedMember:
    """One member's successful fetch, waiting for its Activity to be posted."""

    username: str
    discord_user_id: int
    fetched_at: datetime
    activity: tuple[FeedEntry, ...]


@dataclass(frozen=True)
class PublishSummary:
    posted: int = 0
    rejected: int = 0


@dataclass
class _Progress:
    """What's been posted and refused so far, kept across a failure partway."""

    posted: list[Activity] = field(default_factory=list)
    rejected: list[PostResult] = field(default_factory=list)

    def add(self, result: PostResult) -> None:
        if result.rejection:
            self.rejected.append(result)
        else:
            self.posted.extend(result.activities)


def _activity_line(activity: Activity, rejection: str) -> str:
    entry = activity.entry
    return f"- {activity.username}: {entry.film_title} ({entry.link}) - {rejection}"


class ActivityPoster:
    def __init__(
        self,
        publisher: ActivityPublisher,
        seen: SeenStore,
        limits: RateLimits,
        decorator: ActivityDecorator | None = None,
    ):
        self._publisher = publisher
        self._seen = seen
        self._limits = limits
        self._decorator = decorator

    async def post(self, fetched: list[FetchedMember], notifier: Notifier) -> PublishSummary:
        """Records each message's Activity as soon as it's done with, so a
        failure partway never re-posts what already went out. Activity Discord
        refuses for good is recorded too, and DMed, so it can't block the job.
        A member's `checked_at` only moves on once all of their Activity is."""
        activities = [
            Activity(f.username, entry, discord_user_id=f.discord_user_id)
            for f in fetched
            for entry in f.activity
        ]
        progress = _Progress()
        try:
            await self._publish(await self._decorate(activities), progress)
        except Exception as exc:
            raise PublishInterruptedError(len(progress.posted), len(activities), exc) from exc
        finally:
            await self._report_rejected(progress.rejected, notifier)
        for member in fetched:
            await self._seen.save_checked(member.username, member.fetched_at)
        return PublishSummary(
            posted=len(progress.posted),
            rejected=sum(len(result.activities) for result in progress.rejected),
        )

    async def _decorate(self, activities: list[Activity]) -> list[Activity]:
        """Card extras are best effort: skipped while Letterboxd has asked us to
        wait, and dropped (logged) on a 429, an overrun or any error, so the
        Activity still posts."""
        if not activities or self._decorator is None:
            return activities
        if self._limits.backoff_remaining_seconds():
            logger.info("Rate limited by Letterboxd, posting without second opinions")
            return activities
        try:
            return await asyncio.wait_for(
                self._decorator.add_to(activities), DECORATION_DEADLINE_SECONDS
            )
        except RateLimitedError as exc:
            logger.warning(
                "A Letterboxd film page was rate limited, posting without second opinions"
            )
            self._limits.back_off(exc.retry_after_seconds)
        except TimeoutError:
            logger.warning(
                "Second opinions took over %ds, posting without them", DECORATION_DEADLINE_SECONDS
            )
        except Exception:
            logger.exception("Second opinions failed, posting without them")
        return activities

    async def _publish(self, activities: list[Activity], progress: _Progress) -> None:
        if not activities:
            return
        # Closed promptly if recording fails, rather than left to the GC.
        async with aclosing(self._publisher.publish(activities)) as results:
            async for result in results:
                # Counted before recording: if recording fails, this message is
                # still in the channel, and the failure must say so.
                progress.add(result)
                await self._record_seen(result.activities)

    async def _record_seen(self, activities: Sequence[Activity]) -> None:
        by_member: dict[str, list[SeenEntry]] = {}
        for activity in activities:
            by_member.setdefault(activity.username, []).append(activity.entry.as_seen())
        for username, entries in by_member.items():
            await self._seen.record_seen(username, entries)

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
