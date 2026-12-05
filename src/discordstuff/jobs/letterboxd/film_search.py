"""Finds a film's Letterboxd page from its title, for /film.

Letterboxd's own search sits behind a bot check, so the title goes to OMDb
(which needs OMDB_API_KEY) for the film's IMDb ID, and Letterboxd's
`/imdb/<id>/` address redirects to the film's page. An exact title match is
tried first, since it picks the best-known film ("Dune" is the 2021 one). If
there's none, or Letterboxd has no page for it, OMDb's looser search follows,
which also takes part of a title ("everything everywhere" exactly matches an
obscure 2023 film, but searches to Everything Everywhere All at Once)."""

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Protocol

import httpx

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.client import bot_http_client, retry_after_seconds
from discordstuff.jobs.letterboxd.film_lookup_health import FilmLookupHealth
from discordstuff.jobs.letterboxd.omdb import (
    NOT_FOUND_ERROR,
    OMDB_URL,
    TOO_MANY_RESULTS_ERROR,
    error_of,
    is_answer,
)
from discordstuff.jobs.letterboxd.rate_limits import LookupRefusal, RefusalReason

logger = logging.getLogger(__name__)

LETTERBOXD_BY_IMDB_URL = "https://letterboxd.com/imdb/{imdb_id}/"
_IMDB_ID = re.compile(r"tt[0-9]+")
# Where Letterboxd's /imdb/ address redirects for a film it has (a relative
# Location). For one it doesn't, it answers 200 with no redirect (both checked
# 2026-12-05).
_FILM_PAGE = re.compile(r"https://letterboxd\.com/film/[a-z0-9-]+/")
# How many search results are tried on Letterboxd, best first, so a vague title
# can't send a burst of requests there.
MAX_SEARCH_CANDIDATES = 3


class LookupLimits(Protocol):
    """The Letterboxd job's shared Retry-After back-off, and the server-wide cap
    on commands' Letterboxd requests."""

    def back_off(self, seconds: int) -> None: ...
    def lookup_refusal(self) -> LookupRefusal | None: ...
    def record_lookup(self) -> None: ...


@dataclass(frozen=True)
class FilmQuery:
    """What /film was asked for."""

    title: str
    year: int | None = None

    @property
    def is_blank(self) -> bool:
        return not self.title.strip()

    def describe(self) -> str:
        """e.g. "dune (2021)", as typed."""
        title = self.title.strip()
        return f"{title} ({self.year})" if self.year is not None else title


class FilmStatus(Enum):
    FOUND = auto()
    # OMDb has no film by that title.
    NOT_FOUND = auto()
    # OMDb's search matched too many films to list.
    TOO_VAGUE = auto()
    # OMDb knows the film, but Letterboxd has no page for it.
    NOT_ON_LETTERBOXD = auto()
    BACKING_OFF = auto()
    TOO_MANY_LOOKUPS = auto()
    UNAVAILABLE = auto()


@dataclass(frozen=True)
class FilmMatch:
    """The film OMDb matched to a title. `year` is OMDb's text, not a number:
    it's only ever shown, and can be a range such as "2019–2020"."""

    title: str
    year: str
    imdb_id: str


@dataclass(frozen=True)
class FilmOutcome:
    """FOUND always has a `match` and `url`; NOT_ON_LETTERBOXD a `match`;
    BACKING_OFF and TOO_MANY_LOOKUPS a `retry_in_seconds`. `admins_told` is set
    on UNAVAILABLE once lookups have failed often enough to DM ALERT_LIST."""

    status: FilmStatus
    match: FilmMatch | None = None
    url: str | None = None
    retry_in_seconds: int = 0
    admins_told: bool = False

    def __post_init__(self) -> None:
        if self.status is FilmStatus.FOUND and (self.match is None or self.url is None):
            raise ValueError("a found film needs its match and page URL")
        if self.status is FilmStatus.NOT_ON_LETTERBOXD and self.match is None:
            raise ValueError("a film Letterboxd lacks still needs OMDb's match")

    @property
    def settles_it(self) -> bool:
        """Anything but "Letterboxd has no page" ends the search: a found
        film, or a reason to stop asking (such as a 429)."""
        return self.status is not FilmStatus.NOT_ON_LETTERBOXD

    @property
    def got_an_answer(self) -> bool:
        """Whether OMDb and Letterboxd answered, found or not, rather than the
        lookup failing or being held back by a limit."""
        return self.status not in _NO_ANSWER

    def describe(self) -> str:
        """For logs, e.g. "FOUND tt13238346 https://letterboxd.com/film/past-lives/"."""
        details = [self.status.name, self.match.imdb_id if self.match else None, self.url]
        return " ".join(detail for detail in details if detail)


_NO_ANSWER = frozenset(
    {FilmStatus.UNAVAILABLE, FilmStatus.BACKING_OFF, FilmStatus.TOO_MANY_LOOKUPS}
)


class FilmLookupError(Exception):
    """OMDb or Letterboxd couldn't be asked, or answered with something unreadable."""


class _TooManyResultsError(Exception):
    """OMDb's search matched too many films to list."""


def _to_match(item: Any) -> FilmMatch | None:
    if not isinstance(item, dict):
        return None
    imdb_id = str(item.get("imdbID", ""))
    if not _IMDB_ID.fullmatch(imdb_id):
        return None
    return FilmMatch(
        title=str(item.get("Title", "")), year=str(item.get("Year", "")), imdb_id=imdb_id
    )


def parse_omdb_title(data: Any) -> FilmMatch | None:
    """The film from a decoded exact-title (`t=`) answer, or None if there's none."""
    return _to_match(data) if is_answer(data) else None


def parse_omdb_search(data: Any) -> list[FilmMatch]:
    """The usable films from a decoded search (`s=`) answer, best first."""
    items = data.get("Search") if is_answer(data) else None
    if not isinstance(items, list):
        return []
    matches = (_to_match(item) for item in items)
    return [match for match in matches if match is not None]


class OmdbFilmFinder:
    def __init__(
        self,
        omdb_api_key: str,
        limits: LookupLimits,
        health: FilmLookupHealth,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._omdb_api_key = omdb_api_key
        self._limits = limits
        self._health = health
        self._transport = transport

    async def find(self, query: FilmQuery) -> FilmOutcome:
        """Never raises: every failure, expected or not, is UNAVAILABLE, logged
        and counted towards the DM to ALERT_LIST."""
        refusal = self._refusal()
        if refusal:
            return refusal
        try:
            outcome = await self._look_up(query)
        except FilmLookupError as exc:
            return await self._failed(query, str(exc))
        except Exception as exc:
            # A bug, or an answer shaped in a way nothing expected.
            logger.exception("Unexpected error looking up film %r", query.describe())
            return await self._failed(query, f"unexpected {type(exc).__name__}")
        if outcome.got_an_answer:
            await self._health.record_success()
        return outcome

    async def _look_up(self, query: FilmQuery) -> FilmOutcome:
        try:
            # Redirects aren't followed: the /imdb/ redirect's target is the
            # answer, so the film page itself is never downloaded.
            async with bot_http_client(self._transport, follow_redirects=False) as http_client:
                return await self._find(http_client, query)
        except _TooManyResultsError:
            return FilmOutcome(FilmStatus.TOO_VAGUE)

    async def _failed(self, query: FilmQuery, reason: str) -> FilmOutcome:
        await self._health.record_failure(f"{query.describe()!r}: {reason}")
        return FilmOutcome(FilmStatus.UNAVAILABLE, admins_told=self._health.admins_told)

    def _refusal(self, match: FilmMatch | None = None) -> FilmOutcome | None:
        """Checked before OMDb is asked, and again before every Letterboxd
        request, so one /film can't overrun the cap or ignore a new back-off."""
        refusal = self._limits.lookup_refusal()
        if refusal is None:
            return None
        status = (
            FilmStatus.BACKING_OFF
            if refusal.reason is RefusalReason.BACKING_OFF
            else FilmStatus.TOO_MANY_LOOKUPS
        )
        return FilmOutcome(status, match, retry_in_seconds=refusal.retry_in_seconds)

    async def _find(self, http_client: httpx.AsyncClient, query: FilmQuery) -> FilmOutcome:
        """The exact match if Letterboxd has it, otherwise the first search
        result it has. If none has a page, reports the best of them."""
        title = query.title.strip()
        year_param = {"y": str(query.year)} if query.year is not None else {}
        exact = parse_omdb_title(await self._omdb(http_client, {"t": title, **year_param}))
        exact_outcome = await self._first_settled(http_client, [exact] if exact else [])
        if exact_outcome and exact_outcome.settles_it:
            return exact_outcome
        try:
            searched = parse_omdb_search(await self._omdb(http_client, {"s": title, **year_param}))
        except (_TooManyResultsError, FilmLookupError) as exc:
            # The exact match is a better answer than "too vague" or a failure.
            if exact_outcome is None:
                raise
            logger.info(
                "OMDb search for %r didn't help (%s), replying with the exact match",
                title,
                exc if isinstance(exc, FilmLookupError) else "too many results",
            )
            return exact_outcome
        tried = {exact.imdb_id} if exact else set()
        candidates = [m for m in searched if m.imdb_id not in tried][:MAX_SEARCH_CANDIDATES]
        search_outcome = await self._first_settled(http_client, candidates)
        if search_outcome and search_outcome.settles_it:
            return search_outcome
        return exact_outcome or search_outcome or FilmOutcome(FilmStatus.NOT_FOUND)

    async def _first_settled(
        self, http_client: httpx.AsyncClient, matches: Sequence[FilmMatch]
    ) -> FilmOutcome | None:
        """Tries each match on Letterboxd in turn: the first outcome that
        settles it, else the first "no page", else None if there were none."""
        first_miss: FilmOutcome | None = None
        for match in matches:
            outcome = await self._letterboxd_page(http_client, match)
            if outcome.settles_it:
                return outcome
            first_miss = first_miss or outcome
        return first_miss

    async def _omdb(self, http_client: httpx.AsyncClient, params: dict[str, str]) -> Any:
        """OMDb's decoded answer, or its "not found" error. Any other OMDb error
        raises, so it isn't mistaken for a film that doesn't exist."""
        try:
            response = await http_client.get(
                OMDB_URL, params={**params, "type": "movie", "apikey": self._omdb_api_key}
            )
        except httpx.HTTPError as exc:
            # Only the type: an httpx error's text can include the URL, and the key.
            raise FilmLookupError(f"OMDb request failed: {type(exc).__name__}") from None
        try:
            data = json.loads(response.text)
        except ValueError:
            data = None
        if response.status_code != httpx.codes.OK:
            # 401 is a bad key ("Invalid API key!") or the daily limit ("Request
            # limit reached!"); OMDb's error text tells them apart, and never
            # contains the key.
            detail = f": {error_of(data)}" if data is not None else ""
            raise FilmLookupError(f"OMDb returned HTTP {response.status_code}{detail}")
        if data is None:
            raise FilmLookupError("unreadable OMDb response")
        if is_answer(data) or error_of(data) == NOT_FOUND_ERROR:
            return data
        if error_of(data) == TOO_MANY_RESULTS_ERROR:
            raise _TooManyResultsError
        raise FilmLookupError(f"OMDb error: {error_of(data)}")

    async def _letterboxd_page(
        self, http_client: httpx.AsyncClient, match: FilmMatch
    ) -> FilmOutcome:
        """One Letterboxd request, counted against the server-wide cap, unless
        the cap or a back-off says to stop."""
        refusal = self._refusal(match)
        if refusal:
            return refusal
        self._limits.record_lookup()
        url = LETTERBOXD_BY_IMDB_URL.format(imdb_id=match.imdb_id)
        try:
            response = await http_client.get(url)
        except httpx.HTTPError as exc:
            # Letterboxd's URLs carry no key, so the full error is safe to keep.
            raise FilmLookupError(
                f"Letterboxd request for {url} failed: {describe_exception(exc)}"
            ) from exc
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            seconds = retry_after_seconds(response)
            self._limits.back_off(seconds)
            return FilmOutcome(FilmStatus.BACKING_OFF, match, retry_in_seconds=seconds)
        if response.is_redirect:
            return FilmOutcome(FilmStatus.FOUND, match, _film_page(url, response))
        if response.status_code in (httpx.codes.OK, httpx.codes.NOT_FOUND):
            return FilmOutcome(FilmStatus.NOT_ON_LETTERBOXD, match)
        raise FilmLookupError(f"Letterboxd returned HTTP {response.status_code} for {url}")


def _film_page(url: str, response: httpx.Response) -> str:
    """Where Letterboxd's redirect for `url` points, which must be a film page."""
    location = response.headers.get("Location", "")
    try:
        page = str(response.url.join(location))
    except httpx.InvalidURL:
        raise FilmLookupError(
            f"Letterboxd redirected {url} to an invalid address {location!r}"
        ) from None
    if not _FILM_PAGE.fullmatch(page):
        raise FilmLookupError(f"Letterboxd redirected {url} somewhere unexpected: {page}")
    return page
