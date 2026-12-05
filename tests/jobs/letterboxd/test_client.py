import httpx
import pytest

from discordstuff.jobs.letterboxd.client import (
    FeedUnavailableError,
    LetterboxdClient,
    MemberNotFoundError,
    RateLimitedError,
)
from tests.jobs.letterboxd.feed_fixtures import diary_item, feed


def _client(handler) -> LetterboxdClient:
    return LetterboxdClient(transport=httpx.MockTransport(handler))


async def test_fetches_a_members_feed_with_an_honest_user_agent():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=feed(diary_item(entry_id=7)))

    entries = await _client(handler).fetch_feed("alexexample")

    assert [entry.entry_id for entry in entries] == [7]
    [request] = requests
    assert str(request.url) == "https://letterboxd.com/alexexample/rss/"
    assert request.headers["User-Agent"].startswith("discordstuff")


async def test_a_missing_member_raises_member_not_found():
    with pytest.raises(MemberNotFoundError):
        await _client(lambda request: httpx.Response(404)).fetch_feed("nobody")


@pytest.mark.parametrize(
    ("headers", "expected_seconds"),
    [({"Retry-After": "120"}, 120), ({}, 300), ({"Retry-After": "999999"}, 3600)],
    ids=["retry-after-given", "retry-after-missing", "retry-after-capped-at-an-hour"],
)
async def test_a_429_raises_rate_limited_with_the_wait(headers, expected_seconds):
    with pytest.raises(RateLimitedError) as caught:
        await _client(lambda request: httpx.Response(429, headers=headers)).fetch_feed("alex")

    assert caught.value.retry_after_seconds == expected_seconds


def _raise_network_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused")


@pytest.mark.parametrize(
    "handler",
    [
        lambda request: httpx.Response(503),
        lambda request: httpx.Response(403),
        lambda request: httpx.Response(200, content=b"<html>Just a moment...</html>"),
        _raise_network_error,
    ],
    ids=["5xx", "other-status", "unparseable-body", "network-error"],
)
async def test_other_failures_raise_feed_unavailable(handler):
    with pytest.raises(FeedUnavailableError):
        await _client(handler).fetch_feed("alex")
