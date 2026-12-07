from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import httpx

from discordstuff.errors import describe_exception
from discordstuff.jobs.japan_flights.feeds import FeedParseError, parse_feed
from discordstuff.jobs.japan_flights.models import DealPost, DealSite
from discordstuff.jobs.japan_flights.sites import SITE_PROFILES

# Honest about who's asking, without naming any person behind the bot. Both
# sites' robots.txt allow it; RFD turns away AI agents by name.
USER_AGENT = "discordstuff/0.1 (personal Discord bot reading public deal feeds)"
REQUEST_TIMEOUT_SECONDS = 15
# Retries only failures to establish a connection, never a request the site
# already received, matching the other jobs' clients.
CONNECT_RETRIES = 3
# Statuses a site uses to refuse the bot itself, rather than to report a fault.
REFUSED_STATUSES = frozenset({httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN})
# Used when a 429 has no usable Retry-After, so the bot still backs off.
DEFAULT_RETRY_AFTER_SECONDS = 1800
# A broken or hostile header can't pause a site for longer than this.
MAX_RETRY_AFTER_SECONDS = 6 * 3600


class DealSiteError(Exception):
    """Any failure fetching or reading a Deal site's feed."""


class UnexpectedSiteError(DealSiteError):
    """Anything else that went wrong reading or judging a site's feed, most
    likely a bug. Counted against the site like any failure, and logged with
    its traceback."""

    def __init__(self, cause: Exception) -> None:
        super().__init__(f"unexpected error: {describe_exception(cause)}")
        self.__cause__ = cause


class SiteBlockedError(DealSiteError):
    """The site refused the bot (401/403) or sent it to another host, such as
    RFD's paid bot-access service. Not followed or worked around."""


class RateLimitedError(DealSiteError):
    """The site returned 429: nothing more should be asked of it for
    `retry_after_seconds`."""

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(f"HTTP 429, asked to wait {retry_after_seconds}s")
        self.retry_after_seconds = retry_after_seconds


class DealSiteClient:
    def __init__(
        self,
        clock: Callable[[], datetime],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._transport = transport
        # Only for a Retry-After given as a date.
        self._clock = clock

    async def fetch(self, site: DealSite) -> list[DealPost]:
        """Raises DealSiteError (or a subclass) for every expected failure.
        Redirects aren't followed, so a site sending the bot elsewhere is seen
        as a failure rather than fetched."""
        feed_url = SITE_PROFILES[site].feed_url
        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_SECONDS,
                follow_redirects=False,
                transport=self._transport or httpx.AsyncHTTPTransport(retries=CONNECT_RETRIES),
            ) as http_client:
                response = await http_client.get(feed_url)
        except httpx.HTTPError as exc:
            raise DealSiteError(describe_exception(exc)) from exc
        _raise_for_status(feed_url, response, self._clock())
        try:
            return parse_feed(site, response.content)
        except FeedParseError as exc:
            raise DealSiteError(f"unreadable feed: {exc}") from exc


def _raise_for_status(feed_url: str, response: httpx.Response, now: datetime) -> None:
    status = response.status_code
    if response.is_redirect:
        location = urljoin(feed_url, response.headers.get("Location", ""))
        message = f"HTTP {status} redirect to {location}"
        if urlparse(location).hostname != urlparse(feed_url).hostname:
            raise SiteBlockedError(message)
        raise DealSiteError(message)
    if status in REFUSED_STATUSES:
        raise SiteBlockedError(f"HTTP {status}")
    if status == httpx.codes.TOO_MANY_REQUESTS:
        raise RateLimitedError(_retry_after_seconds(response, now))
    if status != httpx.codes.OK:
        raise DealSiteError(f"HTTP {status}")


def _retry_after_seconds(response: httpx.Response, now: datetime) -> int:
    """Retry-After is either seconds or an HTTP date. Anything else, or none,
    waits the default."""
    raw = response.headers.get("Retry-After", "").strip()
    seconds = _seconds_until(raw, now)
    if seconds is None:
        seconds = DEFAULT_RETRY_AFTER_SECONDS
    return max(0, min(seconds, MAX_RETRY_AFTER_SECONDS))


def _seconds_until(raw: str, now: datetime) -> int | None:
    # ASCII only: "\u00b2".isdigit() is true, but int() can't read it.
    if raw.isascii() and raw.isdigit():
        return int(raw)
    try:
        moment = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return None
    if moment.tzinfo is None:
        # "-0000" means UTC with no source zone, read as a naive time.
        moment = moment.replace(tzinfo=UTC)
    return int((moment - now).total_seconds())
