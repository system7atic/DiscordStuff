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
class FilmRatings:
    """What everyone else rated a film, each on its own site's scale. Any can be
    missing: a new film may have too few ratings for Letterboxd to show an
    average, and IMDb's sites are only asked when an OMDb key is configured."""

    letterboxd: float | None = None  # out of 5
    imdb: float | None = None  # out of 10
    rotten_tomatoes: int | None = None  # percent
    metacritic: int | None = None  # out of 100

    @property
    def consensus(self) -> float | None:
        """The plain mean of every available score, each converted to out of 5."""
        scores = [
            score
            for score in (
                self.letterboxd,
                self.imdb / 2 if self.imdb is not None else None,
                self.rotten_tomatoes / 20 if self.rotten_tomatoes is not None else None,
                self.metacritic / 20 if self.metacritic is not None else None,
            )
            if score is not None
        ]
        return sum(scores) / len(scores) if scores else None


@dataclass(frozen=True)
class SecondOpinion:
    """The easter egg on a card from a member whose own rating says nothing
    about the film (they give everything five stars): a remark about it, and
    what everyone else thought."""

    remark: str
    ratings: FilmRatings


@dataclass(frozen=True)
class Activity:
    username: str
    entry: FeedEntry
    second_opinion: SecondOpinion | None = None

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
