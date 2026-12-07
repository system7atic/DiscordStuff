import httpx

from discordstuff.errors import describe_exception
from discordstuff.jobs.japan_flights.feeds import FeedParseError, parse_feed
from discordstuff.jobs.japan_flights.models import DealPost, DealSite

# Honest about who's asking, without naming any person behind the bot. Both
# sites' robots.txt allow it; RFD turns away AI agents by name.
USER_AGENT = "discordstuff/0.1 (personal Discord bot reading public deal feeds)"
REQUEST_TIMEOUT_SECONDS = 15
# Retries only failures to establish a connection, never a request the site
# already received, matching the other jobs' clients.
CONNECT_RETRIES = 3


class DealFeedError(Exception):
    """Any failure fetching or reading a Deal site's feed."""


class DealFeedClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport

    async def fetch(self, site: DealSite) -> list[DealPost]:
        """Raises DealFeedError for every expected failure. Redirects aren't
        followed: RFD sends bots it won't serve to a paid-access host, and that
        should read as a failure, not be fetched."""
        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_SECONDS,
                follow_redirects=False,
                transport=self._transport or httpx.AsyncHTTPTransport(retries=CONNECT_RETRIES),
            ) as http_client:
                response = await http_client.get(site.feed_url)
        except httpx.HTTPError as exc:
            raise DealFeedError(describe_exception(exc)) from exc
        if response.is_redirect:
            location = response.headers.get("Location", "nowhere")
            raise DealFeedError(f"HTTP {response.status_code} redirect to {location}")
        if response.status_code != httpx.codes.OK:
            raise DealFeedError(f"HTTP {response.status_code}")
        try:
            return parse_feed(site, response.content)
        except FeedParseError as exc:
            raise DealFeedError(f"unreadable feed: {exc}") from exc
