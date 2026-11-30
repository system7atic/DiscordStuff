"""What everyone else rated a film: Letterboxd's average from the film's page,
and IMDb, Rotten Tomatoes and Metacritic through OMDb (www.omdbapi.com), which
needs a free API key. Every failure is logged and leaves that site's score out,
since this only decorates a card and must never stop it posting. The one
exception is a 429 from Letterboxd, which is raised so the Job's shared
back-off covers it."""

import json
import logging
import re
from dataclasses import dataclass, replace

import httpx

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import (
    MAX_REDIRECTS,
    REQUEST_TIMEOUT_SECONDS,
    USER_AGENT,
    RateLimitedError,
    retry_after_seconds,
)
from discordstuff.jobs.letterboxd.models import (
    IMDB_SCALE,
    LETTERBOXD_SCALE,
    METACRITIC_SCALE,
    PERCENT_SCALE,
    FilmRatings,
)

logger = logging.getLogger(__name__)

FILM_PAGE_URL = "https://letterboxd.com/film/{slug}/"
OMDB_URL = "https://www.omdbapi.com/"
# A Diary entry's link is letterboxd.com/<member>/film/<slug>/ (plus /1/ and so
# on for a repeat viewing); the slug names the film.
_FILM_SLUG = re.compile(r"^https://letterboxd\.com/[^/]+/film/(?P<slug>[a-z0-9-]+)/")
_NUMBER = r"[0-9]+(?:\.[0-9]+)?"
# Scoped to the film's own aggregateRating and IMDb button (checked against a
# live page on 2026-11-30), so a review or related film elsewhere on the page
# can't be picked up instead.
_AGGREGATE_RATING = re.compile(
    r'"aggregateRating"\s*:\s*\{[^{}]*?"ratingValue"\s*:\s*(?P<value>' + _NUMBER + ")"
)
_ANCHOR = re.compile(r"<a\b[^>]*>")
_IMDB_BUTTON_MARKER = 'data-track-action="IMDb"'
_IMDB_ID = re.compile(r"imdb\.com/title/(?P<id>tt[0-9]+)")
_IMDB_VALUE = re.compile(r"^(?P<value>" + _NUMBER + r")/10$")
_PERCENT_VALUE = re.compile(r"^(?P<value>[0-9]+)%$")
_METACRITIC_VALUE = re.compile(r"^(?P<value>[0-9]+)/100$")


@dataclass(frozen=True)
class FilmPage:
    """What's read from a Letterboxd film page. Either can be missing: an
    average needs enough ratings first, and not every film is on IMDb."""

    letterboxd_average: float | None
    imdb_id: str | None


def film_slug(entry_link: str) -> str | None:
    match = _FILM_SLUG.match(entry_link)
    return match["slug"] if match else None


def _within(value: float | None, scale: int, what: str) -> float | None:
    """Drops a score outside its scale, which means it was misread."""
    if value is None or 0 <= value <= scale:
        return value
    logger.warning("Ignoring %s score %s, which is outside 0-%d", what, value, scale)
    return None


def _imdb_button_id(html: str) -> str | None:
    for anchor in _ANCHOR.finditer(html):
        if _IMDB_BUTTON_MARKER in anchor[0]:
            imdb_id = _IMDB_ID.search(anchor[0])
            return imdb_id["id"] if imdb_id else None
    return None


def parse_film_page(html: str) -> FilmPage:
    rating = _AGGREGATE_RATING.search(html)
    average = float(rating["value"]) if rating else None
    return FilmPage(
        letterboxd_average=_within(average, LETTERBOXD_SCALE, "Letterboxd"),
        imdb_id=_imdb_button_id(html),
    )


def _score(raw: str, pattern: re.Pattern[str], scale: int, what: str) -> float | None:
    match = pattern.match(raw.strip())
    return _within(float(match["value"]), scale, what) if match else None


def _whole(value: float | None) -> int | None:
    return int(value) if value is not None else None


def parse_omdb(body: str) -> FilmRatings:
    """IMDb, Rotten Tomatoes and Metacritic scores from an OMDb response. A
    film OMDb doesn't know, or a score it lacks ("N/A"), is left out."""
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("Response") != "True":
        return FilmRatings()
    by_source = {
        rating.get("Source"): str(rating.get("Value", ""))
        for rating in data.get("Ratings") or []
        if isinstance(rating, dict)
    }
    return FilmRatings(
        imdb=_score(by_source.get("Internet Movie Database", ""), _IMDB_VALUE, IMDB_SCALE, "IMDb"),
        rotten_tomatoes=_whole(
            _score(
                by_source.get("Rotten Tomatoes", ""),
                _PERCENT_VALUE,
                PERCENT_SCALE,
                "Rotten Tomatoes",
            )
        ),
        metacritic=_whole(
            _score(
                by_source.get("Metacritic", ""), _METACRITIC_VALUE, METACRITIC_SCALE, "Metacritic"
            )
        ),
    )


class FilmRatingsClient:
    def __init__(self, omdb_api_key: str | None, transport: httpx.AsyncBaseTransport | None = None):
        self._omdb_api_key = omdb_api_key
        self._transport = transport

    async def ratings_for(self, entry_link: str) -> FilmRatings:
        slug = film_slug(entry_link)
        if slug is None:
            logger.warning("Can't tell which film %r is, so no second opinion", entry_link)
            return FilmRatings()
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
            transport=self._transport,
        ) as http_client:
            page = await self._film_page(http_client, slug)
            ratings = FilmRatings(letterboxd=page.letterboxd_average, imdb_id=page.imdb_id)
            if page.imdb_id and self._omdb_api_key:
                omdb = await self._omdb(http_client, page.imdb_id)
                ratings = replace(omdb, letterboxd=ratings.letterboxd, imdb_id=ratings.imdb_id)
        return ratings

    async def _film_page(self, http_client: httpx.AsyncClient, slug: str) -> FilmPage:
        """Raises RateLimitedError on a 429, so the Job backs off."""
        nothing = FilmPage(letterboxd_average=None, imdb_id=None)
        try:
            response = await http_client.get(FILM_PAGE_URL.format(slug=slug))
        except httpx.HTTPError as exc:
            logger.warning("Couldn't fetch Letterboxd film %r: %s", slug, describe_exception(exc))
            return nothing
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise RateLimitedError(retry_after_seconds(response))
        if response.status_code != httpx.codes.OK:
            logger.warning("Letterboxd film %r returned HTTP %d", slug, response.status_code)
            return nothing
        return parse_film_page(response.text)

    async def _omdb(self, http_client: httpx.AsyncClient, imdb_id: str) -> FilmRatings:
        # The key travels in the query string, as OMDb requires. Nothing here
        # logs the URL or an exception's text (which can include it), and
        # httpx's own request logging is off below WARNING.
        try:
            response = await http_client.get(
                OMDB_URL, params={"i": imdb_id, "apikey": self._omdb_api_key}
            )
        except httpx.HTTPError as exc:
            logger.warning("Couldn't fetch OMDb ratings for %s: %s", imdb_id, type(exc).__name__)
            return FilmRatings()
        if response.status_code != httpx.codes.OK:
            # 401 means a bad or missing key, which would fail for every film.
            logger.warning("OMDb returned HTTP %d for %s", response.status_code, imdb_id)
            return FilmRatings()
        try:
            return parse_omdb(response.text)
        except (ValueError, TypeError) as exc:
            logger.warning("Unreadable OMDb response for %s: %s", imdb_id, exc)
            return FilmRatings()
