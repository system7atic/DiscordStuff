"""/film failing again and again, reported once to ALERT_LIST with a recovery
DM, like a Letterboxd outage. What usually causes it doesn't clear on its own:
a bad or expired OMDb key, OMDb's daily request limit, or Letterboxd blocking
its /imdb/ address (which diary polling never uses, so it wouldn't notice)."""

import logging

from discordstuff.jobs.letterboxd.health import FAILURES_BEFORE_ALERT
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)


class FilmLookupHealth:
    """Held in memory: after a restart mid-failure the DM can repeat once, and a
    recovery DM owed from before it is dropped."""

    def __init__(self, notifier: Notifier) -> None:
        self._notifier = notifier
        self._failures = 0
        self._alerted = False

    @property
    def admins_told(self) -> bool:
        """Whether ALERT_LIST has been DMed about the current run of failures."""
        return self._alerted

    async def record_failure(self, reason: str) -> None:
        """Counts a lookup that failed, DMing once when the run of failures
        reaches the threshold. `reason` must never contain the OMDb key."""
        self._failures += 1
        logger.warning("Film lookup failed (%d in a row): %s", self._failures, reason)
        if self._failures < FAILURES_BEFORE_ALERT or self._alerted:
            return
        self._alerted = True
        logger.error("/film keeps failing, DMing ALERT_LIST: %s", reason)
        await self._notifier.send_error(
            Notification(
                title="/film lookups keep failing",
                body=f"{self._failures} lookups in a row failed, so every /film is failing. "
                f"Latest: {reason}",
            )
        )

    async def record_success(self) -> None:
        """A lookup that got an answer, found or not: ends any run of failures,
        sending the recovery DM if a failure DM went out."""
        was_alerted = self._alerted
        self._failures = 0
        self._alerted = False
        if was_alerted:
            logger.info("/film lookups are working again")
            await self._notifier.send_error(
                Notification(
                    title="/film lookups are working again",
                    body="A film lookup succeeded after the failures reported earlier.",
                )
            )
