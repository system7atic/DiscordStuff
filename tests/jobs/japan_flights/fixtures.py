"""Atom feeds shaped like the real RFD and YVR Deals ones, and stand-ins for the
Japan flights job's collaborators."""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

from discordstuff.jobs.japan_flights.job import PublishResult
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.notifications.base import Notification

T0 = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def atom(*entries: str, title: str = "Feed") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        f"<title>{title}</title>{''.join(entries)}</feed>"
    ).encode()


def rfd_entry(
    thread_id: int,
    title: str,
    *,
    content: str = "<p>Deal details</p>",
    published: str = "2026-12-06T21:30:50-05:00",
) -> str:
    """RFD escapes its titles twice, so a `"` arrives as `&amp;quot;`."""
    link = (
        f"https://forums.redflagdeals.com/viewtopic.php?t={thread_id}"
        f"&amp;p={thread_id * 10}#p{thread_id * 10}"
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


def deal(
    site: DealSite,
    post_id: str,
    *,
    title: str = "Vancouver to Tokyo, Japan - $679 roundtrip",
    tags: frozenset[str] = frozenset({"vancouver", "japan"}),
    minutes: int = 0,
) -> DealPost:
    return DealPost(
        site=site,
        post_id=post_id,
        title=title,
        url=f"https://example.com/{post_id}",
        published_at=T0 + timedelta(minutes=minutes),
        summary="",
        tags=tags,
    )


class FakeSource:
    """Each site's posts, or an exception to raise."""

    def __init__(self, feeds: dict[DealSite, list[DealPost] | Exception]):
        self.feeds = dict(feeds)

    async def fetch(self, site: DealSite) -> list[DealPost]:
        result = self.feeds.get(site, [])
        if isinstance(result, Exception):
            raise result
        return list(result)


class FakeSeen:
    def __init__(self, seeded: Sequence[DealSite] = ()):
        self.seeded = set(seeded)
        self.seen: set[tuple[DealSite, str]] = set()

    async def is_seeded(self, site: DealSite) -> bool:
        return site in self.seeded

    async def seed(self, site: DealSite, posts: Sequence[DealPost]) -> None:
        self.seeded.add(site)
        await self.record_seen(posts)

    async def list_seen(self, site: DealSite) -> set[str]:
        return {post_id for seen_site, post_id in self.seen if seen_site is site}

    async def record_seen(self, posts: Sequence[DealPost]) -> None:
        self.seen.update((post.site, post.post_id) for post in posts)


class FakePublisher:
    """Posts each deal in its own message, refusing the IDs in `refuse`."""

    def __init__(self, refuse: Sequence[str] = ()):
        self.refuse = set(refuse)
        self.posted: list[DealPost] = []

    async def publish(self, posts: Sequence[DealPost]) -> AsyncIterator[PublishResult]:
        for post in posts:
            if post.post_id in self.refuse:
                yield PublishResult((post,), "400 Bad Request")
                continue
            self.posted.append(post)
            yield PublishResult((post,))


class FakeNotifier:
    def __init__(self) -> None:
        self.errors: list[Notification] = []

    async def send_bookable_movies(self, theatre_movies: object) -> None:
        raise AssertionError("the Japan flights job never sends bookable movies")

    async def send_error(self, notification: Notification) -> None:
        self.errors.append(notification)
