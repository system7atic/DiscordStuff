"""Atom feeds shaped like the real RFD and YVR Deals ones, and stand-ins for the
Japan flights job's collaborators."""

from collections.abc import AsyncGenerator, Sequence
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

from discordstuff.jobs.japan_flights.models import DealPost, DealSite, PublishResult, SiteReads
from discordstuff.notifications.base import Notification

T0 = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def atom(*entries: str, title: str = "Feed") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        f"<title>{title}</title>{''.join(entries)}</feed>"
    ).encode()


def rfd_entry(
    post_id: int,
    title: str,
    *,
    content: str = "<p>Deal details</p>",
    published: str = "2026-12-06T21:30:50-05:00",
) -> str:
    """RFD escapes its titles twice, so a `"` arrives as `&amp;quot;`."""
    link = (
        f"https://forums.redflagdeals.com/viewtopic.php?t={post_id}"
        f"&amp;p={post_id * 10}#p{post_id * 10}"
    )
    return (
        f"<entry><title>{escape(escape(title))}</title>"
        f'<link href="{link}"/><id>{link}</id>'
        f"<published>{published}</published><updated>{published}</updated>"
        f'<category term="Hot Deals"/><content type="html">{escape(content)}</content></entry>'
    )


def yvr_entry(
    slug: str,
    title: str,
    tags: Sequence[str],
    *,
    content: str = "<p>Fares</p>",
    published: str = "2026-11-23T08:24:36-07:00",
) -> str:
    url = f"https://www.yvrdeals.com/{slug}"
    categories = "".join(f'<category term="{tag}"/>' for tag in tags)
    return (
        f"<entry><title>{escape(title)}</title>"
        f'<link rel="alternate" href="{url}"/><id>tag:yvrdeals.com,2026:{slug}</id>'
        f"<published>{published}</published>{categories}"
        f'<content type="html">{escape(content)}</content></entry>'
    )


def post(
    site: DealSite,
    post_id: str,
    *,
    title: str = "[ZIPAIR] Vancouver to Tokyo, Japan - $679 roundtrip",
    summary: str = "",
    tags: frozenset[str] = frozenset({"vancouver", "japan"}),
    minutes: int = 0,
) -> DealPost:
    """A Deal post published `minutes` after T0, a Japan flight deal on either
    site unless the title or tags say otherwise."""
    return DealPost(
        site=site,
        post_id=post_id,
        title=title,
        url=f"https://example.com/{post_id}",
        published_at=T0 + timedelta(minutes=minutes),
        summary=summary,
        tags=tags,
    )


class FakeClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, minutes: float) -> None:
        self.now += timedelta(minutes=minutes)


class FakeFetcher:
    """Each site's posts, or an exception to raise. Counts requests per site."""

    def __init__(self, feeds: dict[DealSite, list[DealPost] | Exception]) -> None:
        self.feeds = dict(feeds)
        self.requests: list[DealSite] = []

    async def fetch(self, site: DealSite) -> list[DealPost]:
        self.requests.append(site)
        result = self.feeds.get(site, [])
        if isinstance(result, Exception):
            raise result
        return list(result)


class FakeSeen:
    """Sites in `seeded` start out seeded and last read at `read_at`. Reading
    anything about a site in `broken` fails, as a database outage would."""

    def __init__(
        self,
        seeded: Sequence[DealSite] = (),
        read_at: datetime = T0,
        broken: Sequence[DealSite] = (),
    ) -> None:
        self.reads_by_site = {site: SiteReads(read_at, read_at) for site in seeded}
        self.seen: set[tuple[DealSite, str]] = set()
        self.broken = set(broken)

    async def reads(self, site: DealSite) -> SiteReads | None:
        if site in self.broken:
            raise ConnectionError("database unavailable")
        return self.reads_by_site.get(site)

    async def seed(self, site: DealSite, deals: Sequence[DealPost], read_at: datetime) -> None:
        self.reads_by_site[site] = SiteReads(read_at, read_at)
        await self.record_seen(deals)

    async def mark_read(self, site: DealSite, read_at: datetime) -> None:
        seeded_at = self.reads_by_site[site].seeded_at
        self.reads_by_site[site] = SiteReads(seeded_at, read_at)

    async def list_seen_deal_ids(self, site: DealSite) -> set[str]:
        return {post_id for seen_site, post_id in self.seen if seen_site is site}

    async def record_seen(self, deals: Sequence[DealPost]) -> None:
        self.seen.update((deal.site, deal.post_id) for deal in deals)


class FakePublisher:
    """Posts each deal in its own message, refusing the IDs in `refuse` and
    failing (as Discord being down would) on any in `fail_on`."""

    def __init__(self, refuse: Sequence[str] = (), fail_on: Sequence[str] = ()) -> None:
        self.refuse = set(refuse)
        self.fail_on = set(fail_on)
        self.posted: list[DealPost] = []

    async def publish(self, deals: Sequence[DealPost]) -> AsyncGenerator[PublishResult, None]:
        for deal in deals:
            if deal.post_id in self.fail_on:
                raise RuntimeError("Discord is down")
            if deal.post_id in self.refuse:
                yield PublishResult((deal,), "400 Bad Request")
                continue
            self.posted.append(deal)
            yield PublishResult((deal,))


class FakeNotifier:
    def __init__(self) -> None:
        self.errors: list[Notification] = []

    async def send_bookable_movies(self, theatre_movies: object) -> None:
        raise AssertionError("the Japan flights job never sends bookable movies")

    async def send_error(self, notification: Notification) -> None:
        self.errors.append(notification)
