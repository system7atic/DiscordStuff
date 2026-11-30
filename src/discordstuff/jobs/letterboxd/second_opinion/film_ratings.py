"""What everyone else rated a film: Letterboxd's average from the film's page,
and IMDb, Rotten Tomatoes and Metacritic through OMDb (www.omdbapi.com), which
needs a free API key. Every failure is logged and leaves that site's score out,
since this only decorates a card and must never stop it posting."""

import json
import logging
import re
from dataclasses import replace

import httpx

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import REQUEST_TIMEOUT_SECONDS, USER_AGENT
from discordstuff.jobs.letterboxd.models import FilmRatings

logger = logging.getLogger(__name__)

FILM_PAGE_URL = "https://letterboxd.com/film/{slug}/"
OMDB_URL = "https://www.omdbapi.com/"
# A Diary entry's link is letterboxd.com/<member>/film/<slug>/ (plus /1/ and so
# on for a repeat viewing); the slug names the film.
_FILM_SLUG = re.compile(r"^https://letterboxd\.com/[^/]+/film/(?P<slug>[a-z0-9-]+)/")
_RATING_VALUE = re.compile(r'"ratingValue"\s*:\s*(?P<value>[0-9.]+)')
_IMDB_ID = re.compile(r"imdb\.com/title/(?P<id>tt[0-9]+)")
_PERCENT = re.compile(r"^(?P<value>[0-9]+)%$")
_OUT_OF = re.compile(r"^(?P<value>[0-9.]+)/(?:10|100)$")


def film_slug(entry_link: str) -> str | None:
    match = _FILM_SLUG.match(entry_link)
    return match["slug"] if match else None


def parse_film_page(html: str) -> tuple[float | None, str | None]:
    """The Letterboxd average out of 5 and the film's IMDb ID, each None if
    the page doesn't show it (an average needs enough ratings first)."""
    rating = _RATING_VALUE.search(html)
    imdb_id = _IMDB_ID.search(html)
    return (float(rating["value"]) if rating else None, imdb_id["id"] if imdb_id else None)


def _number(raw: str, pattern: re.Pattern[str]) -> float | None:
    match = pattern.match(raw.strip())
    return float(match["value"]) if match else None


def parse_omdb(body: str) -> FilmRatings:
    """IMDb, Rotten Tomatoes and Metacritic scores from an OMDb response. A
    film OMDb doesn't know, or a score it lacks, is left out."""
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("Response") != "True":
        return FilmRatings()
    by_source = {
        rating.get("Source"): str(rating.get("Value", ""))
        for rating in data.get("Ratings") or []
        if isinstance(rating, dict)
    }
    imdb = _number(by_source.get("Internet Movie Database", ""), _OUT_OF)
    rotten = _number(by_source.get("Rotten Tomatoes", ""), _PERCENT)
    metacritic = _number(by_source.get("Metacritic", ""), _OUT_OF)
    return FilmRatings(
        imdb=imdb,
        rotten_tomatoes=int(rotten) if rotten is not None else None,
        metacritic=int(metacritic) if metacritic is not None else None,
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
            transport=self._transport,
        ) as http_client:
            letterboxd, imdb_id = await self._letterboxd(http_client, slug)
            ratings = FilmRatings(letterboxd=letterboxd)
            if imdb_id and self._omdb_api_key:
                ratings = replace(await self._omdb(http_client, imdb_id), letterboxd=letterboxd)
        return ratings

    async def _letterboxd(
        self, http_client: httpx.AsyncClient, slug: str
    ) -> tuple[float | None, str | None]:
        try:
            response = await http_client.get(FILM_PAGE_URL.format(slug=slug))
        except httpx.HTTPError as exc:
            logger.warning("Couldn't fetch Letterboxd film %r: %s", slug, describe_exception(exc))
            return None, None
        if response.status_code != httpx.codes.OK:
            logger.warning("Letterboxd film %r returned HTTP %d", slug, response.status_code)
            return None, None
        return parse_film_page(response.text)

    async def _omdb(self, http_client: httpx.AsyncClient, imdb_id: str) -> FilmRatings:
        # The key travels in the query string, as OMDb requires. Nothing here
        # logs the URL, and httpx's own request logging is off below WARNING.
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
