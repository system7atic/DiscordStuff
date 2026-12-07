import logging

from discordstuff.jobs.japan_flights.client import (
    DealSiteError,
    SiteBlockedError,
    UnexpectedSiteError,
)
from discordstuff.jobs.japan_flights.models import DealSite
from discordstuff.jobs.japan_flights.sites import SITE_PROFILES
from discordstuff.notifications.base import Notification, Notifier

logger = logging.getLogger(__name__)

# One failed fetch is often a blip, so ALERT_LIST hears only once a site has
# failed this many polls in a row (90 minutes at the default interval). A site
# blocking the bot is no blip, so that's DMed straight away.
FAILURES_BEFORE_DM = 3
MISSED_DEALS_NOTE = (
    "Japan flight deals posted meanwhile are still caught once it works again, unless it's out for "
    "longer than its feed reaches back. If any may have been missed, you'll get a DM."
)


class SiteHealth:
    """Counts each Deal site's failed fetches in a row and DMs ALERT_LIST: once
    when a site keeps failing, once when it blocks the bot (even if it was
    already reported as failing for another reason), and once when it works
    again. Kept in memory: a restart only resets the count."""

    def __init__(self) -> None:
        self._failures: dict[DealSite, int] = {}
        self._reported_failing: frozenset[DealSite] = frozenset()
        self._reported_blocked: frozenset[DealSite] = frozenset()

    async def record_failure(
        self, site: DealSite, error: DealSiteError, notifier: Notifier
    ) -> None:
        failures = self._failures.get(site, 0) + 1
        self._failures = {**self._failures, site: failures}
        logger.warning(
            "Couldn't read the %s feed (%d in a row): %s",
            site.display_name,
            failures,
            error,
            # A bug's traceback is the only way to find it.
            exc_info=error.__cause__ if isinstance(error, UnexpectedSiteError) else None,
        )
        if isinstance(error, SiteBlockedError):
            if site not in self._reported_blocked:
                self._reported_blocked = self._reported_blocked | {site}
                await notifier.send_error(_blocked_report(site, error))
            return
        if failures >= FAILURES_BEFORE_DM and not self._was_reported(site):
            self._reported_failing = self._reported_failing | {site}
            await notifier.send_error(_failing_report(site, failures, error))

    async def record_success(self, site: DealSite, notifier: Notifier) -> None:
        failures = self._failures.get(site, 0)
        if not failures:
            return
        self._failures = {**self._failures, site: 0}
        logger.info("The %s feed is readable again after %d failures", site.display_name, failures)
        if not self._was_reported(site):
            return
        self._reported_failing = self._reported_failing - {site}
        self._reported_blocked = self._reported_blocked - {site}
        await notifier.send_error(
            Notification(
                title=f"Japan flight deals: {site.display_name} works again",
                body=f"Its feed is readable again after {failures} failed polls.",
                url=SITE_PROFILES[site].feed_url,
            )
        )

    def _was_reported(self, site: DealSite) -> bool:
        return site in self._reported_failing or site in self._reported_blocked


def _failing_report(site: DealSite, failures: int, error: DealSiteError) -> Notification:
    return Notification(
        title=f"Japan flight deals: the {site.display_name} feed keeps failing",
        body=f"{failures} polls in a row failed. Latest: {error}\n\n{MISSED_DEALS_NOTE}",
        url=SITE_PROFILES[site].feed_url,
    )


def _blocked_report(site: DealSite, error: SiteBlockedError) -> Notification:
    name = site.display_name
    profile = SITE_PROFILES[site]
    known_behaviour = f" {profile.block_note}" if profile.block_note else ""
    return Notification(
        title=f"Japan flight deals: {name} is blocking the bot",
        body=(
            f"{name} answered the bot's request for its feed with {error}. That usually "
            f"means the site has started turning bots away.{known_behaviour} The job doesn't "
            f"follow or get around that, so no Japan flight deals from {name} are posted "
            "until the site serves the feed again. It keeps checking each poll."
            f"\n\n{MISSED_DEALS_NOTE}"
        ),
        url=profile.feed_url,
    )
