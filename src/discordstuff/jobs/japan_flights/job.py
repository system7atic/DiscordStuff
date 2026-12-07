import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import NamedTuple, Protocol

from discordstuff.errors import describe_exception
from discordstuff.jobs.japan_flights.client import DealSiteError, RateLimitedError
from discordstuff.jobs.japan_flights.health import SiteHealth
from discordstuff.jobs.japan_flights.models import DealPost, DealSite, SiteReads
from discordstuff.jobs.japan_flights.posting import DealPoster, DealPublisher
from discordstuff.jobs.japan_flights.sites import SITES, is_japan_flight_deal
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)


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


class SiteCheckError(Exception):
    """Checking one Deal site failed outside reading its feed, such as in the
    database. Raised once the other sites are done, so the scheduler DMs it."""

    def __init__(self, site_name: str, cause: Exception) -> None:
        super().__init__(f"checking {site_name} failed: {describe_exception(cause)}")
        self.__cause__ = cause


class _Feed(NamedTuple):
    posts: list[DealPost]
    deals: list[DealPost]


@dataclass(frozen=True)
class _SiteCheck:
    """One seeded site's successful read, waiting for its new deals to post
    before it's marked read."""

    site: DealSite
    read_at: datetime
    new_deals: tuple[DealPost, ...]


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
        self._poster = DealPoster(publisher, seen)
        self._clock = clock
        self._health = SiteHealth()
        # When each site that answered 429 may be asked again.
        self._resume_at: dict[DealSite, datetime] = {}
        # Each site's last read already DMed as a gap, so it's DMed once.
        self._gap_reported_for: dict[DealSite, datetime] = {}

    async def run(self, notifier: Notifier) -> None:
        """Checks every site, so one site failing never stops the other, even
        when it's the database that fails. Database and posting failures still
        reach the scheduler, which DMs them. A site with new deals is only marked
        read once they're posted, so if posting keeps failing until they drop out
        of its feed, the missed-deal DM still goes out."""
        checks, failure = await self._check_all(notifier)
        await self._mark_read(check for check in checks if not check.new_deals)
        new_deals = sorted(
            (deal for check in checks for deal in check.new_deals),
            key=lambda deal: deal.published_at,
        )
        if new_deals:
            summary = await self._poster.post(new_deals, notifier)
            logger.info(
                "Posted %d of %d new Japan flight deals, %d refused by Discord",
                summary.posted,
                len(new_deals),
                summary.refused,
            )
        await self._mark_read(check for check in checks if check.new_deals)
        if failure is not None:
            raise failure

    async def _check_all(self, notifier: Notifier) -> tuple[list[_SiteCheck], Exception | None]:
        """Each site's check. One that fails outside reading the feed, such as
        in the database, is logged and skipped, and the first such failure is
        returned to raise once the other sites' deals are posted."""
        checks: list[_SiteCheck] = []
        failure: Exception | None = None
        for site in DealSite:
            try:
                check = await self._check(site, notifier)
            except Exception as exc:
                name = SITES[site].display_name
                logger.exception("Couldn't check %s for Japan flight deals", name)
                failure = failure or SiteCheckError(name, exc)
                continue
            if check is not None:
                checks = [*checks, check]
        return checks, failure

    async def _check(self, site: DealSite, notifier: Notifier) -> _SiteCheck | None:
        """The site's Japan flight deals not posted yet. The first successful
        read of a site records its current deals silently, and nothing published
        before it is ever posted, so neither turning the job on nor widening
        what counts as a deal can post deals that are already old."""
        feed = await self._read(site, notifier)
        if feed is None:
            return None
        read_at = self._clock()
        name = SITES[site].display_name
        reads = await self._seen.reads(site)
        if reads is None:
            await self._seen.seed(site, feed.deals, read_at)
            logger.info(
                "Seeded %s with %d current Japan flight deals, none posted", name, len(feed.deals)
            )
            return None
        await self._report_any_gap(site, feed.posts, reads.last_read_at, notifier)
        seen = await self._seen.list_seen(site)
        new_deals = tuple(
            deal
            for deal in feed.deals
            if deal.post_id not in seen and deal.published_at > reads.seeded_at
        )
        logger.info(
            "%s: %d posts, %d Japan flight deals, %d new",
            name,
            len(feed.posts),
            len(feed.deals),
            len(new_deals),
        )
        return _SiteCheck(site, read_at, new_deals)

    async def _read(self, site: DealSite, notifier: Notifier) -> _Feed | None:
        """The site's posts and the Japan flight deals among them, or None if it
        couldn't or mustn't be read now. Any failure reading it, even a bug,
        counts against the site's health rather than stopping the other site."""
        name = SITES[site].display_name
        resume_at = self._resume_at.get(site)
        if resume_at is not None and self._clock() < resume_at:
            logger.info("Skipping %s, asked to wait until %s", name, resume_at)
            return None
        try:
            posts = await self._fetcher.fetch(site)
            feed = _Feed(posts, [post for post in posts if is_japan_flight_deal(post)])
        except RateLimitedError as exc:
            self._resume_at = {
                **self._resume_at,
                site: self._clock() + timedelta(seconds=exc.retry_after_seconds),
            }
            # Counted like any failure, so a site that keeps asking the bot to
            # wait is DMed once it has done so 3 polls in a row.
            await self._health.record_failure(site, exc, notifier)
            return None
        except DealSiteError as exc:
            await self._health.record_failure(site, exc, notifier)
            return None
        except Exception as exc:
            logger.exception("Unexpected error reading %s", name)
            error = DealSiteError(f"unexpected error: {describe_exception(exc)}")
            await self._health.record_failure(site, error, notifier)
            return None
        await self._health.record_success(site, notifier)
        return feed

    async def _mark_read(self, checks: Iterable[_SiteCheck]) -> None:
        for check in checks:
            await self._seen.mark_read(check.site, check.read_at)

    async def _report_any_gap(
        self, site: DealSite, posts: list[DealPost], last_read_at: datetime, notifier: Notifier
    ) -> None:
        """A feed only holds a site's newest posts. If even its oldest is newer
        than the last read, posts in between have dropped out of it unseen, after
        the bot was off or the site failed for longer than the feed reaches back.
        DMed once per gap: while posting keeps failing, the site's last read
        doesn't move, and the same gap would otherwise be DMed every poll."""
        oldest = min((post.published_at for post in posts), default=None)
        if oldest is None or oldest <= last_read_at:
            return
        if self._gap_reported_for.get(site) == last_read_at:
            return
        self._gap_reported_for = {**self._gap_reported_for, site: last_read_at}
        info = SITES[site]
        name = info.display_name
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
                url=info.browse_url,
            )
        )
