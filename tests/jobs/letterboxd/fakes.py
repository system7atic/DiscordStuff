"""In-memory stand-ins for the Letterboxd Job's collaborators."""

import zlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from discordstuff.jobs.letterboxd.models import FeedEntry, FollowedMember, PostResult, SeenEntry

T0 = datetime(2026, 11, 29, 22, 0, tzinfo=UTC)


def discord_id(username: str) -> int:
    """A fixed, distinct Discord user ID for each test member, so tests can
    keep naming members by Letterboxd username."""
    return 10**17 + zlib.crc32(username.encode())


def entry(
    entry_id: int,
    *,
    reviewed: bool = False,
    published_at: datetime | None = None,
    rewatch: bool = False,
    liked: bool = False,
    member_name: str = "Alex Example",
    film_title: str = "Past Lives",
) -> FeedEntry:
    return FeedEntry(
        entry_id=entry_id,
        reviewed=reviewed,
        member_name=member_name,
        film_title=film_title,
        film_year=2023,
        rating=4.0,
        rewatch=rewatch,
        liked=liked,
        watched_date=None,
        poster_url=None,
        link=f"https://letterboxd.com/alex/film/{entry_id}/",
        published_at=published_at or T0 + timedelta(hours=1),
    )


class FakeClock:
    def __init__(self, now: datetime = T0):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeFeeds:
    """Each member's feed: a list of entries, or an exception to raise."""

    def __init__(self, feeds: dict[str, list[FeedEntry] | Exception] | None = None):
        self.feeds = dict(feeds or {})
        self.requested: list[str] = []

    async def fetch_feed(self, username: str) -> list[FeedEntry]:
        self.requested.append(username)
        feed = self.feeds[username]
        if isinstance(feed, Exception):
            raise feed
        return list(feed)


class InMemoryMembers:
    def __init__(self) -> None:
        self.members: dict[str, FollowedMember] = {}
        self.seen: dict[str, dict[int, bool]] = {}

    async def list_all(self) -> list[FollowedMember]:
        return [self.members[name] for name in sorted(self.members)]

    async def get(self, username: str) -> FollowedMember | None:
        return self.members.get(username)

    async def get_by_discord_user(self, discord_user_id: int) -> FollowedMember | None:
        return next(
            (m for m in self.members.values() if m.discord_user_id == discord_user_id), None
        )

    async def add_seeded(self, member: FollowedMember, entries: list[SeenEntry]) -> bool:
        if member.username in self.members or await self.get_by_discord_user(
            member.discord_user_id
        ):
            return False
        self.members[member.username] = member
        self.seen[member.username] = {e.entry_id: e.reviewed for e in entries}
        return True

    async def remove(self, discord_user_id: int) -> str | None:
        member = await self.get_by_discord_user(discord_user_id)
        if member is None:
            return None
        self.seen.pop(member.username, None)
        del self.members[member.username]
        return member.username

    async def save_health(self, member: FollowedMember) -> None:
        self.members[member.username] = member

    async def save_checked(self, username: str, checked_at: datetime) -> None:
        self.members[username] = replace(self.members[username], checked_at=checked_at)

    async def list_seen(self, username: str) -> dict[int, bool]:
        return dict(self.seen[username])

    async def record_seen(self, username: str, entries: list[SeenEntry]) -> None:
        self.seen[username].update({e.entry_id: e.reviewed for e in entries})

    def put(self, username: str, **health) -> None:
        """Sets a member's stored failure state directly, for arranging a test."""
        self.members[username] = replace(self.members[username], **health)


class RecordingPublisher:
    """Posts one message per call with every Activity in it, unless told to
    fail: `fail_with` raises before anything posts, `fail_after` raises once
    that many Activity have posted (one per message), and `refuse` lists entry
    IDs Discord refuses for good."""

    def __init__(self) -> None:
        self.posts: list[list] = []
        self.fail_with: Exception | None = None
        self.fail_after: int | None = None
        self.refuse: set[int] = set()

    async def publish(self, activities):
        if self.fail_with:
            raise self.fail_with
        if self.fail_after is not None:
            for index, activity in enumerate(activities):
                if index == self.fail_after:
                    raise RuntimeError("Discord went away partway")
                self.posts.append([activity])
                yield PostResult((activity,))
            return
        refused = tuple(a for a in activities if a.entry.entry_id in self.refuse)
        accepted = [a for a in activities if a.entry.entry_id not in self.refuse]
        if accepted:
            self.posts.append(accepted)
            yield PostResult(tuple(accepted))
        if refused:
            yield PostResult(refused, rejection="HTTPException: 400 Bad Request")


class RecordingNotifier:
    def __init__(self) -> None:
        self.errors: list = []

    async def send_bookable_movies(self, theatre_movies) -> None:
        raise AssertionError("the Letterboxd job must never use the Cineplex path")

    async def send_error(self, notification) -> None:
        self.errors.append(notification)


async def no_sleep(seconds: float) -> None:
    return None
