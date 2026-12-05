import logging
import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

logger = logging.getLogger(__name__)

# Server-wide: at most this many Letterboxd requests may be made for commands
# (/refresh-letterboxd and /film together) per window. Only there to stop a
# runaway script or abuser hammering Letterboxd through the bot, so it's set
# well above anything a person would do.
MAX_LOOKUPS_PER_WINDOW = 100
LOOKUP_WINDOW = timedelta(minutes=1)
SECONDS_PER_MINUTE = 60


def describe_window(window: timedelta) -> str:
    """How a reply words the window, e.g. "a minute" or "every 90 seconds"."""
    seconds = int(window.total_seconds())
    if seconds % SECONDS_PER_MINUTE:
        return f"every {seconds} seconds"
    minutes = seconds // SECONDS_PER_MINUTE
    return "a minute" if minutes == 1 else f"every {minutes} minutes"


# Derived, so changing the window can't leave the reply saying the old one.
LOOKUP_WINDOW_WORDING = describe_window(LOOKUP_WINDOW)


class RefusalReason(Enum):
    # Letterboxd's Retry-After is still in effect.
    BACKING_OFF = auto()
    # Commands have made the most Letterboxd requests the window allows.
    TOO_MANY_LOOKUPS = auto()


@dataclass(frozen=True)
class LookupRefusal:
    """Why a command mustn't make a Letterboxd request yet, and for how long."""

    reason: RefusalReason
    retry_in_seconds: int


def _whole_seconds(delta: timedelta) -> int:
    return max(math.ceil(delta.total_seconds()), 0)


class RateLimits:
    """Letterboxd's Retry-After back-off, shared by polls, follows, refreshes and
    /film, plus the server-wide cap on Letterboxd requests made for commands
    (refreshes and /film). Held in memory, so a restart clears both."""

    def __init__(self, clock: Callable[[], datetime]):
        self._clock = clock
        self._retry_until: datetime | None = None
        self._lookups: deque[datetime] = deque()

    def back_off(self, seconds: int) -> None:
        logger.warning("Letterboxd rate limited us, backing off for %ds", seconds)
        self._retry_until = self._clock() + timedelta(seconds=seconds)

    def backoff_remaining_seconds(self) -> int:
        """Whole seconds left of a Retry-After, or 0 once it's passed."""
        if self._retry_until is None:
            return 0
        return _whole_seconds(self._retry_until - self._clock())

    def lookup_refusal(self) -> LookupRefusal | None:
        """None if a command may make a Letterboxd request now. The back-off
        is checked first: it's Letterboxd's own limit, the cap only ours."""
        wait = self.backoff_remaining_seconds()
        if wait:
            return LookupRefusal(RefusalReason.BACKING_OFF, wait)
        wait = self.lookup_wait_seconds()
        if wait:
            return LookupRefusal(RefusalReason.TOO_MANY_LOOKUPS, wait)
        return None

    def lookup_wait_seconds(self) -> int:
        """0 if a command may make a Letterboxd request now, otherwise how long
        until the oldest request in the rolling window ages out."""
        now = self._clock()
        while self._lookups and now - self._lookups[0] >= LOOKUP_WINDOW:
            self._lookups.popleft()
        if len(self._lookups) < MAX_LOOKUPS_PER_WINDOW:
            return 0
        return _whole_seconds(self._lookups[0] + LOOKUP_WINDOW - now)

    def record_lookup(self) -> None:
        """Counts a command's Letterboxd request that's about to be made,
        whatever its result."""
        self._lookups.append(self._clock())
