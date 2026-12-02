import logging
import math
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# Server-wide: at most this many refreshes may request a feed per window. Only
# there to stop a runaway script or abuser hammering Letterboxd through the bot,
# so it's set well above anything a person would do.
MAX_REFRESHES_PER_WINDOW = 100
REFRESH_WINDOW = timedelta(minutes=1)
SECONDS_PER_MINUTE = 60


def describe_window(window: timedelta) -> str:
    """How a reply words the window, e.g. "a minute" or "every 90 seconds"."""
    seconds = int(window.total_seconds())
    if seconds % SECONDS_PER_MINUTE:
        return f"every {seconds} seconds"
    minutes = seconds // SECONDS_PER_MINUTE
    return "a minute" if minutes == 1 else f"every {minutes} minutes"


# Derived, so changing the window can't leave the reply saying the old one.
REFRESH_WINDOW_WORDING = describe_window(REFRESH_WINDOW)


def _whole_seconds(delta: timedelta) -> int:
    return max(math.ceil(delta.total_seconds()), 0)


class RateLimits:
    """Letterboxd's Retry-After back-off, shared by polls, follows and refreshes,
    plus the server-wide refresh cap. Held in memory, so a restart clears both."""

    def __init__(self, clock: Callable[[], datetime]):
        self._clock = clock
        self._retry_until: datetime | None = None
        self._refresh_requests: deque[datetime] = deque()

    def back_off(self, seconds: int) -> None:
        logger.warning("Letterboxd rate limited us, backing off for %ds", seconds)
        self._retry_until = self._clock() + timedelta(seconds=seconds)

    def backoff_remaining_seconds(self) -> int:
        """Whole seconds left of a Retry-After, or 0 once it's passed."""
        if self._retry_until is None:
            return 0
        return _whole_seconds(self._retry_until - self._clock())

    def refresh_wait_seconds(self) -> int:
        """0 if a refresh may request a feed now, otherwise how long until the
        oldest request in the rolling window ages out."""
        now = self._clock()
        while self._refresh_requests and now - self._refresh_requests[0] >= REFRESH_WINDOW:
            self._refresh_requests.popleft()
        if len(self._refresh_requests) < MAX_REFRESHES_PER_WINDOW:
            return 0
        return _whole_seconds(self._refresh_requests[0] + REFRESH_WINDOW - now)

    def record_refresh_request(self) -> None:
        """Counts a refresh that's about to request a feed, whatever the result."""
        self._refresh_requests.append(self._clock())
