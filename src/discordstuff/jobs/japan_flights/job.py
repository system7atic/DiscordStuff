import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from discordstuff.jobs.japan_flights.client import DealFeedError
from discordstuff.jobs.japan_flights.health import SiteHealth
from discordstuff.jobs.japan_flights.matching import is_japan_flight_deal
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PublishResult:
    """Posts that are done with: posted, or refused by Discord for good with
    the reason why."""

    posts: tuple[DealPost, ...]
    rejection: str | None = None


class DealSource(Protocol):
    async def fetch(self, site: DealSite) -> list[DealPost]: ...


class SeenPostStore(Protocol):
    async def is_seeded(self, site: DealSite) -> bool: ...
    async def seed(self, site: DealSite, posts: Sequence[DealPost]) -> None: ...
    async def list_seen(self, site: DealSite) -> set[str]: ...
    async def record_seen(self, posts: Sequence[DealPost]) -> None: ...


class DealPublisher(Protocol):
    def publish(self, posts: Sequence[DealPost]) -> AsyncIterator[PublishResult]: ...


class JapanFlightsJob:
    """Watches each Deal site for new Japan flight deals and posts them. Depends
    on no other Job's code, and uses the Notifier only for failure DMs."""

    name = "japan-flights"

    def __init__(
        self,
        client: DealSource,
        seen: SeenPostStore,
        publisher: DealPublisher,
        health: SiteHealth | None = None,
    ):
        self._client = client
        self._seen = seen
        self._publisher = publisher
        self._health = health or SiteHealth()

    async def run(self, notifier: Notifier) -> None:
        """Checks every site, so one site failing never stops the other.
        Database and Discord errors propagate to the scheduler."""
        new_posts: list[DealPost] = []
        for site in DealSite:
            new_posts.extend(await self._check(site, notifier))
        if not new_posts:
            return
        await self._post(sorted(new_posts, key=lambda post: post.published_at), notifier)

    async def _check(self, site: DealSite, notifier: Notifier) -> list[DealPost]:
        """The site's Japan flight deals not posted yet. The first successful
        read of a site records its current deals silently, so turning the job
        on doesn't post deals that are already old."""
        try:
            posts = await self._client.fetch(site)
        except DealFeedError as exc:
            await self._health.record_failure(site, exc, notifier)
            return []
        await self._health.record_success(site, notifier)
        deals = [post for post in posts if is_japan_flight_deal(post)]
        if not await self._seen.is_seeded(site):
            await self._seen.seed(site, deals)
            logger.info(
                "Seeded %s with %d current Japan flight deals, none posted",
                site.display_name,
                len(deals),
            )
            return []
        seen = await self._seen.list_seen(site)
        new = [deal for deal in deals if deal.post_id not in seen]
        logger.info(
            "%s: %d posts, %d Japan flight deals, %d new",
            site.display_name,
            len(posts),
            len(deals),
            len(new),
        )
        return new

    async def _post(self, deals: list[DealPost], notifier: Notifier) -> None:
        """Each message's deals are recorded as soon as it's sent, so a failure
        partway never posts them again. One Discord refuses outright is recorded
        too, and DMed, rather than retried forever."""
        posted = 0
        async for result in self._publisher.publish(deals):
            await self._seen.record_seen(result.posts)
            if result.rejection is None:
                posted += len(result.posts)
                continue
            titles = ", ".join(repr(post.title) for post in result.posts)
            logger.error("Discord refused Japan flight deals %s: %s", titles, result.rejection)
            await notifier.send_error(
                Notification(
                    title="Japan flight deals: Discord refused a post",
                    body=f"Skipped {titles}: {result.rejection}",
                    url=result.posts[0].url,
                )
            )
        logger.info("Posted %d of %d new Japan flight deals", posted, len(deals))
