import json
from collections.abc import Callable

import httpx
import pytest

from discordstuff.jobs.letterboxd.film_lookup_health import FilmLookupHealth
from discordstuff.jobs.letterboxd.film_search import (
    MAX_SEARCH_CANDIDATES,
    FilmMatch,
    FilmOutcome,
    FilmQuery,
    FilmStatus,
    OmdbFilmFinder,
)
from discordstuff.jobs.letterboxd.rate_limits import MAX_LOOKUPS_PER_WINDOW, RateLimits
from tests.jobs.letterboxd.fakes import FakeClock, RecordingNotifier

PAST_LIVES = {"Title": "Past Lives", "Year": "2023", "imdbID": "tt13238346", "Response": "True"}
EEAAO = {"Title": "Everything Everywhere All at Once", "Year": "2022", "imdbID": "tt6710474"}
OBSCURE = {"Title": "Everything, Everywhere", "Year": "2023", "imdbID": "tt9999999"}
NOT_FOUND = {"Response": "False", "Error": "Movie not found!"}
TOO_MANY = {"Response": "False", "Error": "Too many results."}
FILM_PAGE = "https://letterboxd.com/film/past-lives/"

Handler = Callable[[httpx.Request], httpx.Response]


def _omdb(body: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(status, text=json.dumps(body))


def _search(*films: dict) -> httpx.Response:
    return _omdb({"Search": list(films), "Response": "True"})


def _has_page(request: httpx.Request) -> httpx.Response:
    """Letterboxd's answer for a film it has: a relative redirect."""
    return httpx.Response(302, headers={"Location": "/film/past-lives/"})


def _no_page(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="<html>not found</html>")


def _only_has_pages_for(*imdb_ids: str) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        imdb_id = request.url.path.strip("/").split("/")[-1]
        return _has_page(request) if imdb_id in imdb_ids else _no_page(request)

    return handler


class FakeSites:
    """OMDb answers `exact` to a title lookup and `search` to a search;
    Letterboxd's /imdb/ address is answered by `letterboxd`. Anything else,
    such as the film page itself, is a test failure."""

    def __init__(
        self,
        exact: httpx.Response,
        search: httpx.Response | None = None,
        letterboxd: Handler = _has_page,
    ) -> None:
        self.exact = exact
        self.search = search or _omdb(NOT_FOUND)
        self.letterboxd = letterboxd
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "www.omdbapi.com":
            return self.exact if "t" in request.url.params else self.search
        if request.url.path.startswith("/imdb/"):
            return self.letterboxd(request)
        raise AssertionError(f"unexpected request to {request.url}")

    def omdb_kinds(self) -> list[str]:
        return [
            "t" if "t" in r.url.params else "s"
            for r in self.requests
            if r.url.host == "www.omdbapi.com"
        ]

    def letterboxd_paths(self) -> list[str]:
        return [r.url.path for r in self.requests if r.url.host == "letterboxd.com"]


def _finder(
    sites: FakeSites,
    limits: RateLimits | None = None,
    notifier: RecordingNotifier | None = None,
    health: FilmLookupHealth | None = None,
) -> OmdbFilmFinder:
    return OmdbFilmFinder(
        "test-key",
        limits or RateLimits(FakeClock()),
        health or FilmLookupHealth(notifier or RecordingNotifier()),
        transport=httpx.MockTransport(sites),
    )


async def test_an_exact_title_resolves_to_the_film_page_without_downloading_it():
    sites = FakeSites(_omdb(PAST_LIVES))

    outcome = await _finder(sites).find(FilmQuery("  Past Lives "))

    assert outcome == FilmOutcome(
        FilmStatus.FOUND, FilmMatch("Past Lives", "2023", "tt13238346"), FILM_PAGE
    )
    omdb, letterboxd = sites.requests
    assert omdb.url.params["t"] == "Past Lives"
    assert omdb.url.params["type"] == "movie"
    assert str(letterboxd.url) == "https://letterboxd.com/imdb/tt13238346/"
    assert letterboxd.headers["User-Agent"].startswith("discordstuff")


async def test_the_year_is_passed_to_omdb():
    sites = FakeSites(_omdb(PAST_LIVES))

    await _finder(sites).find(FilmQuery("Past Lives", 2023))

    assert sites.requests[0].url.params["y"] == "2023"


async def test_a_title_with_no_exact_match_falls_back_to_omdb_search():
    sites = FakeSites(_omdb(NOT_FOUND), search=_search(PAST_LIVES))

    outcome = await _finder(sites).find(FilmQuery("past liv"))

    assert outcome.status is FilmStatus.FOUND
    assert sites.requests[1].url.params["s"] == "past liv"


async def test_an_exact_match_letterboxd_has_never_searches():
    sites = FakeSites(_omdb(PAST_LIVES))

    await _finder(sites).find(FilmQuery("Past Lives"))

    assert sites.omdb_kinds() == ["t"]


async def test_an_exact_match_letterboxd_lacks_falls_back_to_search_results():
    sites = FakeSites(
        _omdb({**OBSCURE, "Response": "True"}),
        search=_search(OBSCURE, EEAAO),
        letterboxd=_only_has_pages_for("tt6710474"),
    )

    outcome = await _finder(sites).find(FilmQuery("everything everywhere"))

    assert outcome.status is FilmStatus.FOUND
    assert outcome.match.imdb_id == "tt6710474"
    # The exact match isn't asked about twice.
    assert sites.letterboxd_paths() == ["/imdb/tt9999999/", "/imdb/tt6710474/"]


async def test_the_same_film_from_both_lookups_is_tried_once_however_omdb_formats_it():
    reformatted = {**OBSCURE, "Title": "EVERYTHING, EVERYWHERE", "Year": "2023–"}
    sites = FakeSites(
        _omdb({**OBSCURE, "Response": "True"}),
        search=_search(reformatted),
        letterboxd=_no_page,
    )

    outcome = await _finder(sites).find(FilmQuery("everything everywhere"))

    assert outcome.status is FilmStatus.NOT_ON_LETTERBOXD
    assert outcome.match.title == "Everything, Everywhere"
    assert sites.letterboxd_paths() == ["/imdb/tt9999999/"]


async def test_no_match_anywhere_is_not_found_and_never_asks_letterboxd():
    sites = FakeSites(_omdb(NOT_FOUND))

    outcome = await _finder(sites).find(FilmQuery("asdkjhqwe"))

    assert outcome == FilmOutcome(FilmStatus.NOT_FOUND)
    assert sites.letterboxd_paths() == []


async def test_a_search_matching_too_many_films_says_so():
    sites = FakeSites(_omdb(NOT_FOUND), search=_omdb(TOO_MANY))

    assert (await _finder(sites).find(FilmQuery("a"))).status is FilmStatus.TOO_VAGUE


async def test_an_exact_match_beats_a_search_matching_too_many_films():
    sites = FakeSites(_omdb(PAST_LIVES), search=_omdb(TOO_MANY), letterboxd=_no_page)

    outcome = await _finder(sites).find(FilmQuery("past lives"))

    assert outcome.status is FilmStatus.NOT_ON_LETTERBOXD
    assert outcome.match.title == "Past Lives"


async def test_at_most_three_search_results_are_tried_on_letterboxd():
    results = [{"Title": f"Film {n}", "Year": "2020", "imdbID": f"tt{n:07d}"} for n in range(6)]
    sites = FakeSites(_omdb(NOT_FOUND), search=_search(*results), letterboxd=_no_page)

    outcome = await _finder(sites).find(FilmQuery("film"))

    assert outcome.status is FilmStatus.NOT_ON_LETTERBOXD
    assert outcome.match.title == "Film 0"
    assert len(sites.letterboxd_paths()) == MAX_SEARCH_CANDIDATES


@pytest.mark.parametrize(
    "letterboxd",
    [_no_page, lambda request: httpx.Response(404)],
    ids=["200 without redirect", "404"],
)
async def test_a_film_letterboxd_has_no_page_for_is_reported_with_omdbs_match(letterboxd):
    outcome = await _finder(FakeSites(_omdb(PAST_LIVES), letterboxd=letterboxd)).find(
        FilmQuery("x")
    )

    assert outcome.status is FilmStatus.NOT_ON_LETTERBOXD
    assert outcome.match.title == "Past Lives"


async def test_a_redirect_anywhere_but_a_film_page_is_unavailable():
    def elsewhere(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "/sign-in/"})

    outcome = await _finder(FakeSites(_omdb(PAST_LIVES), letterboxd=elsewhere)).find(FilmQuery("x"))

    assert outcome.status is FilmStatus.UNAVAILABLE


async def test_a_letterboxd_429_backs_off_the_shared_limits_and_later_lookups_ask_nobody():
    clock = FakeClock()
    limits = RateLimits(clock)

    def rate_limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"})

    first = await _finder(FakeSites(_omdb(PAST_LIVES), letterboxd=rate_limited), limits).find(
        FilmQuery("x")
    )
    clock.advance(20)
    later_sites = FakeSites(_omdb(PAST_LIVES))
    second = await _finder(later_sites, limits).find(FilmQuery("x"))

    assert first.status is FilmStatus.BACKING_OFF and first.retry_in_seconds == 120
    assert second == FilmOutcome(FilmStatus.BACKING_OFF, retry_in_seconds=100)
    assert later_sites.requests == []
    assert limits.backoff_remaining_seconds() == 100


async def test_each_letterboxd_request_counts_against_the_shared_lookup_cap():
    limits = RateLimits(FakeClock())
    for _ in range(MAX_LOOKUPS_PER_WINDOW - 1):
        limits.record_lookup()
    sites = FakeSites(_omdb(PAST_LIVES))

    found = await _finder(sites, limits).find(FilmQuery("Past Lives"))
    capped = await _finder(sites, limits).find(FilmQuery("Past Lives"))

    assert found.status is FilmStatus.FOUND
    assert capped.status is FilmStatus.TOO_MANY_LOOKUPS
    assert capped.retry_in_seconds > 0
    assert len(sites.letterboxd_paths()) == 1


@pytest.mark.parametrize(
    "omdb",
    [
        _omdb({"Response": "False", "Error": "Invalid API key!"}, status=401),
        _omdb({"Response": "False", "Error": "Something went wrong."}),
        httpx.Response(200, text="not json"),
        httpx.Response(503),
    ],
    ids=["bad key", "omdb error", "unreadable", "server error"],
)
async def test_an_omdb_failure_is_unavailable_not_a_missing_film(omdb):
    assert (await _finder(FakeSites(omdb)).find(FilmQuery("x"))).status is FilmStatus.UNAVAILABLE


async def test_a_network_error_is_unavailable_and_never_logs_the_key(caplog):
    def disconnected(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed to connect to {request.url}")

    finder = OmdbFilmFinder(
        "secret-key",
        RateLimits(FakeClock()),
        FilmLookupHealth(RecordingNotifier()),
        httpx.MockTransport(disconnected),
    )

    outcome = await finder.find(FilmQuery("x"))

    assert outcome.status is FilmStatus.UNAVAILABLE
    assert "secret-key" not in caplog.text


async def test_an_omdb_result_without_a_valid_imdb_id_is_skipped():
    bad = {"Title": "Odd", "Year": "2020", "imdbID": "../../etc", "Response": "True"}
    sites = FakeSites(_omdb(bad), search=_search(bad, PAST_LIVES))

    outcome = await _finder(sites).find(FilmQuery("x"))

    assert outcome.match.imdb_id == "tt13238346"


def test_a_found_outcome_must_carry_its_page():
    with pytest.raises(ValueError):
        FilmOutcome(FilmStatus.FOUND, FilmMatch("Past Lives", "2023", "tt13238346"))


# Error handling and logging


async def test_an_omdb_401_keeps_omdbs_error_text_so_a_bad_key_and_the_daily_limit_differ(
    caplog,
):
    limit = _omdb({"Response": "False", "Error": "Request limit reached!"}, status=401)

    await _finder(FakeSites(limit)).find(FilmQuery("dune"))

    assert "OMDb returned HTTP 401: Request limit reached!" in caplog.text
    assert "test-key" not in caplog.text


async def test_repeated_failures_dm_the_admins_once_then_once_on_recovery():
    notifier = RecordingNotifier()
    broken = _omdb({"Response": "False", "Error": "Invalid API key!"}, status=401)
    finder = _finder(FakeSites(broken), notifier=notifier)
    outcomes = [await finder.find(FilmQuery("dune")) for _ in range(5)]

    assert [o.admins_told for o in outcomes] == [False, False, True, True, True]
    [alert] = notifier.errors
    assert alert.title == "/film lookups keep failing"
    assert "Invalid API key!" in alert.body
    assert "test-key" not in alert.body

    health = FilmLookupHealth(notifier)
    working = _finder(FakeSites(_omdb(PAST_LIVES)), health=health)
    for _ in range(3):
        await _finder(FakeSites(broken), health=health).find(FilmQuery("dune"))
    notifier.errors.clear()
    await working.find(FilmQuery("past lives"))

    assert [n.title for n in notifier.errors] == ["/film lookups are working again"]


async def test_a_film_that_isnt_found_counts_as_working_and_resets_the_failure_run():
    notifier = RecordingNotifier()
    health = FilmLookupHealth(notifier)
    for _ in range(2):
        await health.record_failure("OMDb returned HTTP 503")
    finder = _finder(FakeSites(_omdb(NOT_FOUND)), health=health)

    await finder.find(FilmQuery("asdkjhqwe"))
    await health.record_failure("OMDb returned HTTP 503")

    assert notifier.errors == []


async def test_being_held_back_by_a_limit_neither_fails_nor_recovers():
    notifier = RecordingNotifier()
    limits = RateLimits(FakeClock())
    limits.back_off(60)
    finder = _finder(FakeSites(_omdb(PAST_LIVES)), limits, notifier)
    for _ in range(5):
        assert (await finder.find(FilmQuery("x"))).status is FilmStatus.BACKING_OFF

    assert notifier.errors == []


async def test_an_unexpected_error_is_logged_with_its_traceback_and_counted(caplog):
    def broken(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("bug")

    outcome = await _finder(FakeSites(_omdb(PAST_LIVES), letterboxd=broken)).find(FilmQuery("x"))

    assert outcome.status is FilmStatus.UNAVAILABLE
    assert "Unexpected error looking up film 'x'" in caplog.text
    assert "Traceback" in caplog.text


async def test_an_invalid_redirect_address_is_a_lookup_failure_not_a_crash():
    def garbage(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://[::1"})

    outcome = await _finder(FakeSites(_omdb(PAST_LIVES), letterboxd=garbage)).find(FilmQuery("x"))

    assert outcome.status is FilmStatus.UNAVAILABLE


async def test_an_oddly_shaped_omdb_search_answer_finds_nothing_rather_than_crashing():
    sites = FakeSites(_omdb(NOT_FOUND), search=_omdb({"Search": 7, "Response": "True"}))

    assert (await _finder(sites).find(FilmQuery("x"))).status is FilmStatus.NOT_FOUND


async def test_the_cap_is_checked_before_every_letterboxd_request_not_just_the_first():
    limits = RateLimits(FakeClock())
    results = [{"Title": f"Film {n}", "Year": "2020", "imdbID": f"tt{n:07d}"} for n in range(3)]
    sites = FakeSites(_omdb(NOT_FOUND), search=_search(*results), letterboxd=_no_page)
    for _ in range(MAX_LOOKUPS_PER_WINDOW - 2):
        limits.record_lookup()

    outcome = await _finder(sites, limits).find(FilmQuery("film"))

    assert outcome.status is FilmStatus.TOO_MANY_LOOKUPS
    assert len(sites.letterboxd_paths()) == 2


async def test_a_failed_search_after_an_exact_match_letterboxd_lacks_still_names_the_match():
    sites = FakeSites(_omdb(PAST_LIVES), search=httpx.Response(503), letterboxd=_no_page)

    outcome = await _finder(sites).find(FilmQuery("past lives"))

    assert outcome.status is FilmStatus.NOT_ON_LETTERBOXD
    assert outcome.match.title == "Past Lives"


def test_an_outcome_describes_itself_for_the_logs():
    found = FilmOutcome(FilmStatus.FOUND, FilmMatch("Past Lives", "2023", "tt13238346"), FILM_PAGE)

    assert found.describe() == f"FOUND tt13238346 {FILM_PAGE}"
    assert FilmOutcome(FilmStatus.NOT_FOUND).describe() == "NOT_FOUND"
