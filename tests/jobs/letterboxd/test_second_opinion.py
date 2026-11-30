import itertools
import json
import random
from dataclasses import replace

import httpx
import pytest

from discordstuff.jobs.letterboxd.client import RateLimitedError
from discordstuff.jobs.letterboxd.discord.messages import build_activity_embed
from discordstuff.jobs.letterboxd.models import Activity, FilmRatings, SecondOpinion
from discordstuff.jobs.letterboxd.second_opinion import remarks
from discordstuff.jobs.letterboxd.second_opinion.film_ratings import (
    FilmPage,
    FilmRatingsClient,
    film_slug,
    parse_film_page,
    parse_omdb,
)
from discordstuff.jobs.letterboxd.second_opinion.opinions import SecondOpinions
from discordstuff.jobs.letterboxd.second_opinion.remarks import RemarkBag
from tests.jobs.letterboxd.fakes import entry

LINK = "https://letterboxd.com/elmntdark/film/past-lives/"
# Trimmed to the parts read, but shaped like a real film page (2026-11-30).
FILM_PAGE = """
<html><head><meta name="twitter:data2" content="3.91 out of 5" /></head><body>
<a href="http://www.imdb.com/title/tt13238346/maindetails" data-track-action="IMDb">IMDb</a>
<script type="application/ld+json">
/* <![CDATA[ */
{"@type":"Movie","name":"Past Lives","aggregateRating":{"@type":"aggregateRating",
"bestRating":5,"ratingValue":3.91,"ratingCount":812345}}
/* ]]> */
</script></body></html>
"""
OMDB = json.dumps(
    {
        "Response": "True",
        "Ratings": [
            {"Source": "Internet Movie Database", "Value": "7.8/10"},
            {"Source": "Rotten Tomatoes", "Value": "95%"},
            {"Source": "Metacritic", "Value": "94/100"},
        ],
    }
)


def _five_star(username: str = "elmntdark", rating: float | None = 5.0) -> Activity:
    return Activity(username, replace(entry(1), rating=rating, link=LINK))


class FixedRatings:
    def __init__(self, ratings: FilmRatings | Exception):
        self._ratings = ratings
        self.asked: list[str] = []

    async def ratings_for(self, entry_link: str) -> FilmRatings:
        self.asked.append(entry_link)
        if isinstance(self._ratings, Exception):
            raise self._ratings
        return self._ratings


# Reading the sites


def test_the_film_slug_comes_from_the_diary_entry_link_including_repeat_viewings():
    assert film_slug(LINK) == "past-lives"
    assert film_slug("https://letterboxd.com/elmntdark/film/past-lives/1/") == "past-lives"
    assert film_slug("https://example.com/film/past-lives/") is None


def test_a_film_page_gives_the_letterboxd_average_and_imdb_id():
    assert parse_film_page(FILM_PAGE) == FilmPage(letterboxd_average=3.91, imdb_id="tt13238346")


def test_a_film_too_new_for_an_average_has_none():
    assert parse_film_page("<html>no ratings yet</html>") == FilmPage(None, None)


def test_omdb_gives_imdb_rotten_tomatoes_and_metacritic():
    assert parse_omdb(OMDB) == FilmRatings(imdb=7.8, rotten_tomatoes=95, metacritic=94)


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"Response": "False", "Error": "Movie not found!"}),
        json.dumps({"Response": "True", "Ratings": [{"Source": "Metacritic", "Value": "N/A"}]}),
        json.dumps({"Response": "True"}),
    ],
    ids=["unknown-film", "not-available", "no-ratings"],
)
def test_omdb_without_usable_scores_gives_nothing(body):
    assert parse_omdb(body) == FilmRatings()


def test_the_consensus_averages_every_available_score_out_of_5():
    ratings = FilmRatings(letterboxd=4.0, imdb=7.0, metacritic=60)

    assert ratings.consensus == pytest.approx((4.0 + 3.5 + 3.0) / 3)
    assert FilmRatings(letterboxd=2.5).consensus == 2.5
    assert FilmRatings().consensus is None


def test_rotten_tomatoes_is_shown_but_left_out_of_the_consensus():
    # The Tomatometer is the share of positive critics, not a rating.
    assert FilmRatings(letterboxd=3.0, rotten_tomatoes=100).consensus == 3.0
    assert FilmRatings(rotten_tomatoes=95).consensus is None


def _client(omdb_api_key: str | None, film_status: int = 200, omdb_status: int = 200):
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "letterboxd.com":
            return httpx.Response(film_status, text=FILM_PAGE)
        return httpx.Response(omdb_status, text=OMDB)

    return FilmRatingsClient(omdb_api_key, transport=httpx.MockTransport(handle)), requests


async def test_the_client_combines_letterboxd_and_omdb():
    client, requests = _client("key")

    ratings = await client.ratings_for(LINK)

    assert ratings == FilmRatings(
        letterboxd=3.91, imdb=7.8, rotten_tomatoes=95, metacritic=94, imdb_id="tt13238346"
    )
    assert str(requests[0].url) == "https://letterboxd.com/film/past-lives/"
    assert requests[1].url.params["i"] == "tt13238346"


async def test_without_an_omdb_key_only_letterboxd_is_asked():
    client, requests = _client(None)

    assert await client.ratings_for(LINK) == FilmRatings(letterboxd=3.91, imdb_id="tt13238346")
    assert len(requests) == 1


async def test_a_failing_site_only_leaves_its_own_score_out():
    client, _ = _client("bad key", omdb_status=401)
    assert await client.ratings_for(LINK) == FilmRatings(letterboxd=3.91, imdb_id="tt13238346")

    client, requests = _client("key", film_status=503)
    assert await client.ratings_for(LINK) == FilmRatings()
    assert len(requests) == 1  # no IMDb ID without the film page


# Choosing remarks


def test_a_bag_uses_every_remark_before_repeating_and_never_repeats_back_to_back():
    bag = RemarkBag(["a", "b", "c"], random.Random(7))

    draws = [bag.draw() for _ in range(30)]

    for start in range(0, 30, 3):
        assert sorted(draws[start : start + 3]) == ["a", "b", "c"]
    assert all(first != second for first, second in itertools.pairwise(draws))


def test_every_remark_is_unique_plain_text_and_card_sized():
    pools = [
        remarks.GENERAL_REMARKS,
        remarks.LOW_CONSENSUS_REMARKS,
        remarks.AGREEING_REMARKS,
        remarks.NOT_FIVE_REMARKS,
    ]
    every = [remark for pool in pools for remark in pool]

    assert len(remarks.GENERAL_REMARKS) >= 60
    assert len(every) == len(set(every))
    for remark in every:
        assert not set(remark) & set("*_~`|"), remark
        assert len(remark) <= 120, remark


@pytest.mark.parametrize(
    ("rating", "ratings", "pool"),
    [
        (5.0, FilmRatings(letterboxd=3.5), remarks.GENERAL_REMARKS),
        (5.0, FilmRatings(), remarks.GENERAL_REMARKS),
        (5.0, FilmRatings(letterboxd=2.1, imdb=4.0), remarks.LOW_CONSENSUS_REMARKS),
        (5.0, FilmRatings(letterboxd=4.6, imdb=8.9), remarks.AGREEING_REMARKS),
        (3.5, FilmRatings(letterboxd=4.6), remarks.NOT_FIVE_REMARKS),
    ],
    ids=["middling", "unknown", "panned", "acclaimed", "not-five"],
)
async def test_the_remark_fits_how_everyone_else_rated_it(rating, ratings, pool):
    opinions = SecondOpinions(FixedRatings(ratings), random.Random(1))

    [activity] = await opinions.add_to([_five_star(rating=rating)])

    assert activity.second_opinion.remark in pool
    assert activity.second_opinion.ratings == ratings


async def test_only_rated_activity_from_listed_members_gets_a_second_opinion():
    source = FixedRatings(FilmRatings(letterboxd=3.0))
    opinions = SecondOpinions(source, random.Random(1))
    others = [_five_star(username="alex"), _five_star(rating=None)]

    assert await opinions.add_to(others) == others
    assert source.asked == []


async def test_a_lookup_that_blows_up_still_gives_a_remark_and_never_raises():
    opinions = SecondOpinions(FixedRatings(RuntimeError("boom")), random.Random(1))

    [activity] = await opinions.add_to([_five_star()])

    assert activity.second_opinion.remark in remarks.GENERAL_REMARKS
    assert activity.second_opinion.ratings == FilmRatings()


# The card


def test_the_card_shows_the_remark_and_each_sites_score_on_its_own_line():
    opinion = SecondOpinion(
        "Five stars. Shocking absolutely no one.",
        FilmRatings(
            letterboxd=3.91, imdb=7.8, rotten_tomatoes=95, metacritic=94, imdb_id="tt13238346"
        ),
    )

    embed = build_activity_embed(replace(_five_star(), second_opinion=opinion))

    assert embed.description == "Watched\n\n*Five stars. Shocking absolutely no one.*"
    [field] = embed.fields
    assert field.name == "Everyone else"
    assert field.value == (
        "Letterboxd 3.9/5\n"
        "[IMDb 7.8/10](https://www.imdb.com/title/tt13238346/)\n"
        "Rotten Tomatoes 95%\n"
        "Metacritic 94/100"
    )
    assert embed.footer.text == "★★★★★"


def test_with_no_ratings_anywhere_the_card_says_so():
    opinion = SecondOpinion("Five stars, as is tradition.", FilmRatings())

    [field] = build_activity_embed(replace(_five_star(), second_opinion=opinion)).fields

    assert (field.name, field.value) == ("Everyone else", "Nobody else has rated it yet.")


def test_a_card_without_a_second_opinion_has_no_extra_field():
    assert build_activity_embed(_five_star()).fields == []


def test_the_imdb_line_links_to_the_film_even_without_a_score():
    opinion = SecondOpinion("x", FilmRatings(letterboxd=3.0, imdb_id="tt13238346"))

    [field] = build_activity_embed(replace(_five_star(), second_opinion=opinion)).fields

    assert field.value == "Letterboxd 3.0/5\n[IMDb](https://www.imdb.com/title/tt13238346/)"


def test_a_rotten_tomatoes_only_score_is_still_shown():
    opinion = SecondOpinion("x", FilmRatings(rotten_tomatoes=88))

    [field] = build_activity_embed(replace(_five_star(), second_opinion=opinion)).fields

    assert field.value == "Rotten Tomatoes 88%"


def test_only_the_films_own_rating_and_imdb_button_are_read():
    page = """
    <a href="https://www.imdb.com/title/tt0000001/">a link in someone's review</a>
    <script>{"review":{"reviewRating":{"ratingValue":1}}}</script>
    <a href="http://www.imdb.com/title/tt0000002/maindetails" class="micro-button track-event"
       data-track-action="IMDb" target="_blank" >IMDb</a>
    <script>{"aggregateRating":{"bestRating":5,"reviewCount":9,"ratingValue":3.4}}</script>
    """

    assert parse_film_page(page) == FilmPage(letterboxd_average=3.4, imdb_id="tt0000002")


def test_a_film_page_without_an_imdb_button_has_no_imdb_id_even_with_other_links():
    page = '<a href="https://www.imdb.com/title/tt0000001/">elsewhere</a>'

    assert parse_film_page(page).imdb_id is None


@pytest.mark.parametrize(
    ("ratings", "expected"),
    [
        ([{"Source": "Internet Movie Database", "Value": "78/100"}], FilmRatings()),
        ([{"Source": "Internet Movie Database", "Value": "11.2/10"}], FilmRatings()),
        ([{"Source": "Metacritic", "Value": "7/10"}], FilmRatings()),
        ([{"Source": "Rotten Tomatoes", "Value": "140%"}], FilmRatings()),
    ],
    ids=["imdb-on-the-wrong-scale", "imdb-out-of-range", "metacritic-wrong-scale", "rt-over-100"],
)
def test_omdb_scores_on_the_wrong_scale_or_out_of_range_are_dropped(ratings, expected):
    assert parse_omdb(json.dumps({"Response": "True", "Ratings": ratings})) == expected


def test_an_out_of_range_letterboxd_average_is_dropped():
    page = '{"aggregateRating":{"ratingValue":7.5}}'

    assert parse_film_page(page).letterboxd_average is None


async def test_a_429_from_a_film_page_is_raised_so_the_job_backs_off():
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "90"})

    client = FilmRatingsClient("key", transport=httpx.MockTransport(handle))

    with pytest.raises(RateLimitedError) as raised:
        await client.ratings_for(LINK)
    assert raised.value.retry_after_seconds == 90


async def test_second_opinions_pass_a_429_up_rather_than_swallowing_it():
    opinions = SecondOpinions(FixedRatings(RateLimitedError(30)), random.Random(1))

    with pytest.raises(RateLimitedError):
        await opinions.add_to([_five_star()])
