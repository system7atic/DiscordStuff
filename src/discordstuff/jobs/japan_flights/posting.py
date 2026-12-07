"""Posting new Japan flight deals and recording them as seen. Kept apart from
reading the Deal sites so each changes for its own reasons."""

import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Protocol

from discordstuff.errors import describe_exception
from discordstuff.jobs.japan_flights.models import DealPost, PublishResult
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)


class DealPublisher(Protocol):
    def publish(self, deals: Sequence[DealPost]) -> AsyncGenerator[PublishResult, None]:
        """Posts the deals, yielding each message's worth once it's posted or
        refused by Discord for good. Raises on any other failure, leaving the
        rest unposted."""
        ...


class SeenDealRecorder(Protocol):
    async def record_seen(self, deals: Sequence[DealPost]) -> None: ...


class PublishInterruptedError(Exception):
    """Posting stopped partway, and the rest retries next poll. Whatever was
    posted is recorded, unless recording is what failed: then those deals can
    post again next poll."""

    def __init__(self, posted: int, total: int, cause: Exception) -> None:
        super().__init__(
            f"posted {posted} of {total} new Japan flight deals before failing: "
            f"{describe_exception(cause)}. The rest retry next poll."
        )


@dataclass(frozen=True)
class PostSummary:
    posted: int
    refused: int


class DealPoster:
    def __init__(self, publisher: DealPublisher, seen: SeenDealRecorder) -> None:
        self._publisher = publisher
        self._seen = seen

    async def post(self, deals: Sequence[DealPost], notifier: Notifier) -> PostSummary:
        """Records each message's deals as soon as it's done with, so a failure
        partway never posts them again. Deals Discord refuses for good are
        recorded too, and DMed together, rather than retried forever."""
        posted = 0
        refused: list[PublishResult] = []
        try:
            # Closed promptly if recording fails, rather than left to the GC.
            async with aclosing(self._publisher.publish(deals)) as results:
                async for result in results:
                    # Counted before recording: if recording fails, this
                    # message is already in the channel, and the failure must
                    # say so.
                    if result.rejection is None:
                        posted += len(result.deals)
                    else:
                        refused = [*refused, result]
                    await self._seen.record_seen(result.deals)
        except Exception as exc:
            raise PublishInterruptedError(posted, len(deals), exc) from exc
        finally:
            await _report_refused(refused, notifier)
        return PostSummary(posted=posted, refused=sum(len(result.deals) for result in refused))


async def _report_refused(refused: Sequence[PublishResult], notifier: Notifier) -> None:
    lines = [
        f"- {deal.title!r} ({deal.url}): {result.rejection}"
        for result in refused
        for deal in result.deals
    ]
    if not lines:
        return
    logger.error("Discord refused Japan flight deals, skipped them:\n%s", "\n".join(lines))
    await notifier.send_error(
        Notification(
            title=(
                f"Japan flight deals: Discord refused {len(lines)} of them, so they were skipped"
            ),
            body="\n".join(lines),
        )
    )
