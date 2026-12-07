from collections.abc import Callable

import httpx
import pytest

from discordstuff.jobs.japan_flights.client import (
    DealSiteClient,
    DealSiteError,
    RateLimitedError,
    SiteBlockedError,
)
from discordstuff.jobs.japan_flights.models import DealSite
from tests.jobs.japan_flights.fixtures import T0, atom, rfd_entry

pytestmark = pytest.mark.unit

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> DealSiteClient:
    return DealSiteClient(transport=httpx.MockTransport(handler), clock=lambda: T0)


def _always(response: httpx.Response) -> Handler:
    return lambda request: response


async def test_fetches_each_sites_feed_with_an_honest_user_agent() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=atom(rfd_entry(7, "Deal")))

    posts = await _client(handler).fetch(DealSite.RFD)

    assert [post.post_id for post in posts] == ["7"]
    [request] = requests
    assert str(request.url) == "https://forums.redflagdeals.com/feed/forum/9"
    assert request.headers["User-Agent"].startswith("discordstuff")


async def test_a_redirect_to_another_host_is_a_block_and_is_not_followed() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            307, headers={"Location": "https://tollbit.redflagdeals.com/feed/forum/9"}
        )

    with pytest.raises(SiteBlockedError, match="tollbit"):
        await _client(handler).fetch(DealSite.RFD)

    assert len(requests) == 1


async def test_a_redirect_within_the_site_is_an_ordinary_failure() -> None:
    response = httpx.Response(301, headers={"Location": "/"})

    with pytest.raises(DealSiteError, match="forums.redflagdeals.com/") as caught:
        await _client(_always(response)).fetch(DealSite.RFD)

    assert not isinstance(caught.value, SiteBlockedError)


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refusal_is_a_block(status: int) -> None:
    with pytest.raises(SiteBlockedError, match=str(status)):
        await _client(_always(httpx.Response(status))).fetch(DealSite.YVR_DEALS)


@pytest.mark.parametrize(
    ("headers", "expected_seconds"),
    [
        ({"Retry-After": "120"}, 120),
        ({}, 1800),
        ({"Retry-After": "999999"}, 21600),
        ({"Retry-After": "Sun, 06 Dec 2026 14:00:00 GMT"}, 7200),
        ({"Retry-After": "Sun, 06 Dec 2026 11:00:00 GMT"}, 0),
        # A raw byte httpx reads as Latin-1 "²", which passes str.isdigit().
        ({"Retry-After": b"\xb2"}, 1800),
        ({"Retry-After": "soon"}, 1800),
    ],
    ids=[
        "retry-after-given",
        "retry-after-missing",
        "retry-after-capped",
        "retry-after-date",
        "retry-after-date-passed",
        "retry-after-non-ascii-digit",
        "retry-after-unreadable",
    ],
)
async def test_a_429_says_how_long_to_wait(
    headers: dict[str, str | bytes], expected_seconds: int
) -> None:
    response = httpx.Response(429, headers=headers)

    with pytest.raises(RateLimitedError) as caught:
        await _client(_always(response)).fetch(DealSite.RFD)

    assert caught.value.retry_after_seconds == expected_seconds


@pytest.mark.parametrize("status", [404, 500])
async def test_any_other_status_is_an_ordinary_failure(status: int) -> None:
    with pytest.raises(DealSiteError, match=str(status)) as caught:
        await _client(_always(httpx.Response(status))).fetch(DealSite.YVR_DEALS)

    assert type(caught.value) is DealSiteError


async def test_a_network_error_is_a_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(DealSiteError, match="ConnectError"):
        await _client(handler).fetch(DealSite.YVR_DEALS)


async def test_a_body_that_isnt_a_feed_is_a_failure() -> None:
    with pytest.raises(DealSiteError, match="unreadable"):
        await _client(_always(httpx.Response(200, content=b"<html/>"))).fetch(DealSite.YVR_DEALS)
