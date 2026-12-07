import logging
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from discordstuff.jobs.japan_flights.client import DealSiteError, RateLimitedError
from discordstuff.jobs.japan_flights.health import SiteHealth
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.jobs.japan_flights.sites import is_japan_flight_deal
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PublishResult:
    """Japan flight deals that are done with: posted, or refused by Discord for
    good with the reason why."""

    deals: tuple[DealPost, ...]
    rejection: str | None = None


@dataclass(frozen=True)
class SiteReads:
    """When a Deal site was first read (and its deals recorded silently), and
    when it was last read."""

    seeded_at: datetime
    last_read_at: datetime


class DealPostFetcher(Protocol):
    async def fetch(self, site: DealSite) -> list[DealPost]: ...


class SeenPostStore(Protocol):
    async def reads(self, site: DealSite) -> SiteReads | None:
        """None until the site has been seeded."""
        ...

    async def seed(self, site: DealSite, deals: Sequence[DealPost], read_at: datetime) -> None: ...
    async def mark_read(self, site: DealSite, read_at: datetime) -> None: ...
    async def list_seen(self, site: DealSite) -> set[str]: ...
    async def record_seen(self, deals: Sequence[DealPost]) -> None: ...


class DealPublisher(Protocol):
    def publish(self, deals: Sequence[DealPost]) -> AsyncIterator[PublishResult]: ...


def _utc_text(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


class JapanFlightsJob:
    """Watches each Deal site for new Japan flight deals and posts them. Depends
    on no other Job's code, and uses the Notifier only for failure DMs."""

    name = "japan-flights"

    def __init__(
        self,
        fetcher: DealPostFetcher,
        seen: SeenPostStore,
        publisher: DealPublisher,
        clock: Callable[[], datetime],
    ) -> None:
        self._fetcher = fetcher
        self._seen = seen
        self._publisher = publisher
        self._clock = clock
        self._health = SiteHealth()
        # When each site that answered 429 may be asked again.
        self._resume_at: dict[DealSite, datetime] = {}

    async def run(self, notifier: Notifier) -> None:
        """Checks every site, so one site failing never stops the other.
        Database and Discord errors propagate to the scheduler."""
        new_deals = [deal for site in DealSite for deal in await self._check(site, notifier)]
        if new_deals:
            await self._post(sorted(new_deals, key=lambda deal: deal.published_at), notifier)

    async def _check(self, site: DealSite, notifier: Notifier) -> list[DealPost]:
        """The site's Japan flight deals not posted yet. The first successful
        read of a site records its current deals silently, and nothing published
        before it is ever posted, so neither turning the job on nor widening
        what counts as a deal can post deals that are already old."""
        posts = await self._fetch(site, notifier)
        if posts is None:
            return []
        read_at = self._clock()
        deals = [post for post in posts if is_japan_flight_deal(post)]
        reads = await self._seen.reads(site)
        if reads is None:
            await self._seen.seed(site, deals, read_at)
            logger.info(
                "Seeded %s with %d current Japan flight deals, none posted",
                site.display_name,
                len(deals),
            )
            return []
        await self._report_any_gap(site, posts, reads.last_read_at, notifier)
        await self._seen.mark_read(site, read_at)
        seen = await self._seen.list_seen(site)
        new_deals = [
            deal
            for deal in deals
            if deal.post_id not in seen and deal.published_at > reads.seeded_at
        ]
        logger.info(
            "%s: %d posts, %d Japan flight deals, %d new",
            site.display_name,
            len(posts),
            len(deals),
            len(new_deals),
        )
        return new_deals

    async def _fetch(self, site: DealSite, notifier: Notifier) -> list[DealPost] | None:
        """The site's posts, or None if it couldn't or mustn't be read now."""
        resume_at = self._resume_at.get(site)
        if resume_at is not None and self._clock() < resume_at:
            logger.info("Skipping %s, asked to wait until %s", site.display_name, resume_at)
            return None
        try:
            posts = await self._fetcher.fetch(site)
        except RateLimitedError as exc:
            self._resume_at = {
                **self._resume_at,
                site: self._clock() + timedelta(seconds=exc.retry_after_seconds),
            }
            logger.warning("%s rate limited the bot: %s", site.display_name, exc)
            # Counted like any failure, so a site that keeps asking the bot to
            # wait is DMed once it has done so 3 polls in a row.
            await self._health.record_failure(site, exc, notifier)
            return None
        except DealSiteError as exc:
            await self._health.record_failure(site, exc, notifier)
            return None
        await self._health.record_success(site, notifier)
        return posts

    async def _report_any_gap(
        self, site: DealSite, posts: list[DealPost], last_read_at: datetime, notifier: Notifier
    ) -> None:
        """A feed only holds a site's newest posts. If even its oldest is newer
        than the last read, posts in between have dropped out of it unseen, after
        the bot was off or the site failed for longer than the feed reaches back."""
        oldest = min((post.published_at for post in posts), default=None)
        if oldest is None or oldest <= last_read_at:
            return
        name = site.display_name
        logger.warning(
            "%s feed reaches back to %s, but was last read %s: deals may have been missed",
            name,
            oldest,
            last_read_at,
        )
        await notifier.send_error(
            Notification(
                title=f"Japan flight deals: {name} deals may have been missed",
                body=(
                    f"The bot last read {name} at {_utc_text(last_read_at)}, but its feed "
                    f"now only reaches back to {_utc_text(oldest)}. A Japan flight deal "
                    "posted in between wasn't seen. Its Japan flight deals can be checked "
                    "by hand at the link."
                ),
                url=site.details.browse_url,
            )
        )

    async def _post(self, deals: list[DealPost], notifier: Notifier) -> None:
        """Each message's deals are recorded as soon as it's sent, so a failure
        partway never posts them again. One Discord refuses outright is recorded
        too, and DMed, rather than retried forever."""
        posted = 0
        async for result in self._publisher.publish(deals):
            await self._seen.record_seen(result.deals)
            if result.rejection is None:
                posted += len(result.deals)
                continue
            titles = ", ".join(repr(deal.title) for deal in result.deals)
            logger.error("Discord refused Japan flight deals %s: %s", titles, result.rejection)
            await notifier.send_error(
                Notification(
                    title="Japan flight deals: Discord refused a post",
                    body=f"Skipped {titles}: {result.rejection}",
                    url=result.deals[0].url,
                )
            )
        logger.info("Posted %d of %d new Japan flight deals", posted, len(deals))
