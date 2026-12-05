import httpx

from discordstuff.errors import describe_exception
from discordstuff.jobs.letterboxd.feed import FeedParseError, parse_feed
from discordstuff.jobs.letterboxd.models import FeedEntry

FEED_URL = "https://letterboxd.com/{username}/rss/"
PROFILE_URL = "https://letterboxd.com/{username}/"
# Honest about who's asking, without naming any person behind the bot. Sent to
# OMDb too, which /film and second opinions ask about Letterboxd films.
USER_AGENT = "discordstuff/0.1 (personal Discord bot reading public Letterboxd pages)"
REQUEST_TIMEOUT_SECONDS = 15
# Retries only failures to establish a connection, never a request Letterboxd
# already received, matching the Cineplex client.
CONNECT_RETRIES = 3
MAX_REDIRECTS = 3
# Used when a 429 has no usable Retry-After, so we still back off for a while.
DEFAULT_RETRY_AFTER_SECONDS = 300
# A broken or hostile header can't pause the job for longer than this.
MAX_RETRY_AFTER_SECONDS = 3600


class LetterboxdFeedError(Exception):
    """Any failure fetching or reading one member's feed."""


class MemberNotFoundError(LetterboxdFeedError):
    """Letterboxd returned 404: the member doesn't exist (or was renamed)."""


class RateLimitedError(LetterboxdFeedError):
    """Letterboxd returned 429. Nothing more should be requested for
    `retry_after_seconds`."""

    def __init__(self, retry_after_seconds: int):
        super().__init__(f"rate limited, retry after {retry_after_seconds}s")
        self.retry_after_seconds = retry_after_seconds


class FeedUnavailableError(LetterboxdFeedError):
    """Any other failure: a 5xx or unexpected status, a network error, or a body
    that isn't a readable feed."""


def retry_after_seconds(response: httpx.Response) -> int:
    raw = response.headers.get("Retry-After", "").strip()
    seconds = int(raw) if raw.isdigit() else DEFAULT_RETRY_AFTER_SECONDS
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


def bot_http_client(
    transport: httpx.AsyncBaseTransport | None = None, *, follow_redirects: bool = True
) -> httpx.AsyncClient:
    """The HTTP client for every request the bot's Letterboxd job makes, to
    Letterboxd or OMDb: an honest User-Agent, a timeout, and retries of
    failures to connect (never of a request the site already received)."""
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT_SECONDS,
        # On by default here, since httpx's default would count a moved page
        # (such as a trailing-slash or https redirect) as a failure.
        follow_redirects=follow_redirects,
        max_redirects=MAX_REDIRECTS,
        # A fresh transport per client, since closing a client closes it.
        transport=transport or httpx.AsyncHTTPTransport(retries=CONNECT_RETRIES),
    )


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code == httpx.codes.NOT_FOUND:
        raise MemberNotFoundError("Letterboxd returned 404")
    if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
        raise RateLimitedError(retry_after_seconds(response))
    if response.status_code != httpx.codes.OK:
        raise FeedUnavailableError(f"Letterboxd returned HTTP {response.status_code}")


class LetterboxdClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport

    async def fetch_feed(self, username: str) -> list[FeedEntry]:
        """Raises a LetterboxdFeedError subclass for every expected failure."""
        try:
            async with bot_http_client(self._transport) as http_client:
                response = await http_client.get(FEED_URL.format(username=username))
        except httpx.HTTPError as exc:
            raise FeedUnavailableError(describe_exception(exc)) from exc
        _raise_for_status(response)
        try:
            return parse_feed(response.content)
        except FeedParseError as exc:
            raise FeedUnavailableError(f"unreadable feed: {exc}") from exc
