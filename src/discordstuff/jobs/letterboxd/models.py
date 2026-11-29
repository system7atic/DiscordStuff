from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum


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


@dataclass(frozen=True)
class SeenEntry:
    """What's stored about a Diary entry once it's been seen: just enough to
    dedupe, since everything else is re-read from the feed each poll."""

    entry_id: int
    reviewed: bool


@dataclass(frozen=True)
class FollowedMember:
    username: str
    seeded_at: datetime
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
