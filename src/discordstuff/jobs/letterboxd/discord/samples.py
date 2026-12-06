"""Fabricated Activity for /test-letterboxd, so the card layout can be checked
without waiting for a real diary entry or pinging anyone."""

from datetime import UTC, date, datetime, timedelta

from discordstuff.jobs.letterboxd.models import Activity, FeedEntry, FilmRatings, SecondOpinion
from discordstuff.jobs.letterboxd.second_opinion.remarks import (
    GENERAL_REMARKS,
    LOW_CONSENSUS_REMARKS,
    NOT_FIVE_REMARKS,
)

_POSTER_URL = (
    "https://a.ltrbxd.com/resized/sm/upload/tq/6c/uw/7r/"
    "nN4cEJMHJHbJBsp3vvvhtNWLGqg-0-600-0-900-crop.jpg"
)
_START = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
# With Alex's 5, enough to pass 10 embeds and continue in a second message.
_CONTINUATION_COUNT = 10


def _entry(
    entry_id: int,
    member_name: str,
    film_title: str,
    *,
    rating: float | None = 4.0,
    reviewed: bool = False,
    rewatch: bool = False,
    liked: bool = False,
    watched_date: date | None = date(2026, 11, 1),
    poster: bool = True,
) -> FeedEntry:
    return FeedEntry(
        entry_id=entry_id,
        reviewed=reviewed,
        member_name=member_name,
        film_title=film_title,
        film_year=2026,
        rating=rating,
        rewatch=rewatch,
        liked=liked,
        watched_date=watched_date,
        poster_url=_POSTER_URL if poster else None,
        link=f"https://letterboxd.com/sample/film/sample-{entry_id}/",
        published_at=_START + timedelta(minutes=entry_id),
    )


def sample_activities() -> list[Activity]:
    alex = [
        _entry(1, "Alex Example", "Liked Example", rating=4.5, liked=True),
        _entry(2, "Alex Example", "Rewatched Example", rating=3.5, rewatch=True),
        _entry(3, "Alex Example", "Reviewed Example", reviewed=True, watched_date=None),
        _entry(4, "Alex Example", "Unrated Example Without Poster", rating=None, poster=False),
        _entry(5, "Alex Example", "Liked Unrated Example", rating=None, liked=True),
    ]
    sam = [
        _entry(100 + n, "Sam Sample", f"Continuation Example {n + 1}", rating=5.0)
        for n in range(_CONTINUATION_COUNT)
    ]
    return [
        *(Activity("alexexample", entry) for entry in alex),
        *(Activity("samsample", entry) for entry in sam),
        *_second_opinion_samples(),
    ]


def _second_opinion_samples() -> list[Activity]:
    """Cards from a member who rates everything five stars, with made-up
    ratings from everyone else (no site is asked)."""
    name = "Five Star Sample"
    return [
        Activity(
            "fivestarsample",
            _entry(200, name, "Second Opinion Example", rating=5.0),
            SecondOpinion(
                GENERAL_REMARKS[0],
                FilmRatings(
                    letterboxd=3.4,
                    imdb=6.9,
                    rotten_tomatoes=71,
                    metacritic=62,
                    imdb_id="tt0000001",
                ),
            ),
        ),
        Activity(
            "fivestarsample",
            _entry(201, name, "Panned Example", rating=5.0),
            SecondOpinion(
                LOW_CONSENSUS_REMARKS[0],
                FilmRatings(letterboxd=1.9, imdb_id="tt0000002"),
            ),
        ),
        Activity(
            "fivestarsample",
            _entry(202, name, "Not Five Stars Example", rating=4.0),
            SecondOpinion(NOT_FIVE_REMARKS[0], FilmRatings()),
        ),
    ]
