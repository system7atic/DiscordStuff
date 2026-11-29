"""Fabricated Activity for /test-letterboxd, so the card layout can be checked
without waiting for a real diary entry or pinging anyone."""

from datetime import UTC, date, datetime, timedelta

from discordstuff.jobs.letterboxd.models import Activity, FeedEntry

_POSTER_URL = (
    "https://a.ltrbxd.com/resized/sm/upload/tq/6c/uw/7r/"
    "nN4cEJMHJHbJBsp3vvvhtNWLGqg-0-600-0-900-crop.jpg"
)
_START = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
# Enough for Sam's Activity to pass Discord's 40-component cap and continue.
_CONTINUATION_COUNT = 10


def _entry(
    entry_id: int,
    member_name: str,
    film_title: str,
    *,
    rating: float | None = 4.0,
    reviewed: bool = False,
    rewatch: bool = False,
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
        watched_date=watched_date,
        poster_url=_POSTER_URL if poster else None,
        link=f"https://letterboxd.com/sample/film/sample-{entry_id}/",
        published_at=_START + timedelta(minutes=entry_id),
    )


def sample_activities() -> list[Activity]:
    alex = [
        _entry(1, "Alex Example", "Watched Example", rating=4.5),
        _entry(2, "Alex Example", "Rewatched Example", rating=3.5, rewatch=True),
        _entry(3, "Alex Example", "Reviewed Example", reviewed=True, watched_date=None),
        _entry(4, "Alex Example", "Unrated Example Without Poster", rating=None, poster=False),
    ]
    sam = [
        _entry(100 + n, "Sam Sample", f"Continuation Example {n + 1}", rating=5.0)
        for n in range(_CONTINUATION_COUNT)
    ]
    return [
        *(Activity("alexexample", entry) for entry in alex),
        *(Activity("samsample", entry) for entry in sam),
    ]
