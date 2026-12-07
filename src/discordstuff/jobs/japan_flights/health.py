import logging

from discordstuff.jobs.japan_flights.models import DealSite
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# One failed fetch is often a blip, so ALERT_LIST hears only once a site has
# failed this many polls in a row (90 minutes at the default interval).
FAILURES_BEFORE_ALERT = 3


class SiteHealth:
    """Counts each Deal site's failed fetches in a row, DMing ALERT_LIST once
    when a site keeps failing and once when it recovers. Kept in memory: a
    restart only resets the count."""

    def __init__(self) -> None:
        self._failures: dict[DealSite, int] = {}

    async def record_failure(self, site: DealSite, error: Exception, notifier: Notifier) -> None:
        failures = self._failures.get(site, 0) + 1
        self._failures = {**self._failures, site: failures}
        logger.warning(
            "Couldn't read the %s feed (%d in a row): %s", site.display_name, failures, error
        )
        if failures == FAILURES_BEFORE_ALERT:
            await notifier.send_error(
                Notification(
                    title=f"Japan flight deals: the {site.display_name} feed keeps failing",
                    body=f"{failures} polls in a row failed. Latest: {error}",
                    url=site.feed_url,
                )
            )

    async def record_success(self, site: DealSite, notifier: Notifier) -> None:
        failures = self._failures.get(site, 0)
        if not failures:
            return
        self._failures = {**self._failures, site: 0}
        logger.info("The %s feed is readable again after %d failures", site.display_name, failures)
        if failures >= FAILURES_BEFORE_ALERT:
            await notifier.send_error(
                Notification(
                    title=f"Japan flight deals: the {site.display_name} feed works again",
                    body=f"Readable again after {failures} failed polls.",
                    url=site.feed_url,
                )
            )
