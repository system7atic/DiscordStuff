from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum


@dataclass(frozen=True)
class SeenEntry:
    """What's stored about a Diary entry once it's been seen: just enough to
    dedupe, since everything else is re-read from the feed each poll."""

    entry_id: int
    reviewed: bool


@dataclass(frozen=True)
class FeedEntry:
    """One Diary entry as read from a member's RSS feed."""

    entry_id: int
    reviewed: bool
    member_name: str
    film_title: str
    film_year: int | None
    rating: float | None
    rewatch: bool
    watched_date: date | None
    poster_url: str | None
    link: str
    published_at: datetime

    def as_seen(self) -> SeenEntry:
        return SeenEntry(entry_id=self.entry_id, reviewed=self.reviewed)


@dataclass(frozen=True)
class FollowedMember:
    """`checked_at` is when the last fetch whose Activity was all posted began.
    It starts as `seeded_at`, and dedupe uses it to tell an old entry sliding
    back into the feed from a new one."""

    username: str
    seeded_at: datetime
    checked_at: datetime
    flagged_at: datetime | None = None
    consecutive_failures: int = 0
    failure_alerted: bool = False

    @property
    def is_flagged(self) -> bool:
        return self.flagged_at is not None


class ActivityKind(Enum):
    WATCHED = "Watched"
    REWATCHED = "Rewatched"
    REVIEWED = "Reviewed"


@dataclass(frozen=True)
class Activity:
    username: str
    entry: FeedEntry

    @property
    def kind(self) -> ActivityKind:
        # "Reviewed" takes priority over "rewatched" (spec section 5).
        if self.entry.reviewed:
            return ActivityKind.REVIEWED
        return ActivityKind.REWATCHED if self.entry.rewatch else ActivityKind.WATCHED


@dataclass(frozen=True)
class PostResult:
    """Activity whose message is done with: posted, or, when `rejection` says
    why, refused by Discord for good (retrying the same post can't succeed)."""

    activities: tuple[Activity, ...]
    rejection: str | None = None
