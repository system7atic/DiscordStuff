import httpx
import pytest

from discordstuff.jobs.japan_flights.client import DealFeedClient, DealFeedError
from discordstuff.jobs.japan_flights.models import DealSite
from tests.jobs.japan_flights.fixtures import atom, rfd_entry


def _client(handler) -> DealFeedClient:
    return DealFeedClient(transport=httpx.MockTransport(handler))


async def test_fetches_each_sites_feed_with_an_honest_user_agent():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=atom(rfd_entry(7, "Deal")))

    posts = await _client(handler).fetch(DealSite.RFD)

    assert [post.post_id for post in posts] == ["7"]
    [request] = requests
    assert str(request.url) == "https://forums.redflagdeals.com/feed/forum/9"
    assert request.headers["User-Agent"].startswith("discordstuff")


async def test_a_redirect_is_a_failure_and_is_not_followed():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            307, headers={"Location": "https://tollbit.redflagdeals.com/feed/forum/9"}
        )

    with pytest.raises(DealFeedError, match="tollbit"):
        await _client(handler).fetch(DealSite.RFD)

    assert len(requests) == 1


@pytest.mark.parametrize("status", [403, 404, 500])
async def test_any_other_status_is_a_failure(status):
    with pytest.raises(DealFeedError, match=str(status)):
        await _client(lambda request: httpx.Response(status)).fetch(DealSite.YVR_DEALS)


async def test_a_network_error_is_a_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(DealFeedError, match="ConnectError"):
        await _client(handler).fetch(DealSite.YVR_DEALS)


async def test_a_body_that_isnt_a_feed_is_a_failure():
    with pytest.raises(DealFeedError, match="unreadable"):
        await _client(lambda request: httpx.Response(200, content=b"<html/>")).fetch(
            DealSite.YVR_DEALS
        )
