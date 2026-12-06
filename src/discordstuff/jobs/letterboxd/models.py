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
    liked: bool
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
    back into the feed from a new one. `discord_user_id` is the Discord user
    who is this Letterboxd member: one each, both ways."""

    username: str
    discord_user_id: int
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


# Each site's scale: the most its score can be.
LETTERBOXD_SCALE = 5
IMDB_SCALE = 10
PERCENT_SCALE = 100  # Rotten Tomatoes
METACRITIC_SCALE = 100


def _out_of_5(score: float | None, scale: int) -> float | None:
    return score * LETTERBOXD_SCALE / scale if score is not None else None


@dataclass(frozen=True)
class FilmRatings:
    """What everyone else rated a film, each on its own site's scale, plus its
    IMDb ID for linking. Any can be missing: a new film may have too few
    ratings for Letterboxd to show an average, and IMDb, Rotten Tomatoes and
    Metacritic come from OMDb, which is only asked when a key is configured."""

    letterboxd: float | None = None  # out of LETTERBOXD_SCALE
    imdb: float | None = None  # out of IMDB_SCALE
    rotten_tomatoes: int | None = None  # percent
    metacritic: int | None = None  # out of METACRITIC_SCALE
    imdb_id: str | None = None  # e.g. tt13238346

    @property
    def imdb_url(self) -> str | None:
        return f"https://www.imdb.com/title/{self.imdb_id}/" if self.imdb_id else None

    @property
    def consensus(self) -> float | None:
        """The plain mean of the Letterboxd, IMDb and Metacritic scores, each
        converted to out of 5. Not shown on the card; it picks the remark.
        Rotten Tomatoes is left out: its Tomatometer is the share of critics
        who were positive, not how good they thought the film was, so it isn't
        a rating to average."""
        scores = [
            score
            for score in (
                self.letterboxd,
                _out_of_5(self.imdb, IMDB_SCALE),
                _out_of_5(self.metacritic, METACRITIC_SCALE),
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
    """`discord_name` is the linked Discord user's server nickname, looked up
    when posting. Without it (they've left the server, or the lookup failed)
    the card's author line falls back to the Letterboxd display name."""

    username: str
    entry: FeedEntry
    second_opinion: SecondOpinion | None = None
    discord_user_id: int | None = None
    discord_name: str | None = None

    @property
    def author_name(self) -> str:
        """Who the card's author line names."""
        return self.discord_name or self.entry.member_name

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
