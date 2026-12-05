import logging
import random
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from discordstuff.jobs.letterboxd.client import RateLimitedError
from discordstuff.jobs.letterboxd.models import Activity, FilmRatings, SecondOpinion
from discordstuff.jobs.letterboxd.second_opinion.remarks import (
    AGREEING_REMARKS,
    GENERAL_REMARKS,
    LOW_CONSENSUS_REMARKS,
    NOT_FIVE_REMARKS,
    RemarkBag,
)

logger = logging.getLogger(__name__)

# Followed members (lowercase usernames) whose own rating says nothing about a
# film, because they give everything five stars. Their cards get a second
# opinion.
SECOND_OPINION_MEMBERS = frozenset({"elmntdark"})
FIVE_STARS = 5.0
# Out of 5: everyone else's verdict at or below LOW counts as panned, and at or
# above AGREES as a genuine five-star film.
LOW_CONSENSUS = 2.75
AGREEING_CONSENSUS = 4.25


class RatingsSource(Protocol):
    async def ratings_for(self, entry_link: str) -> FilmRatings: ...


class SecondOpinions:
    """Adds a second opinion to each rated Activity from a SECOND_OPINION_MEMBERS
    member, leaving everything else as it is. It's an easter egg, so a failure
    only costs the card its second opinion. The one thing raised is a
    RateLimitedError from Letterboxd, so the Job can back off."""

    def __init__(
        self,
        ratings: RatingsSource,
        rng: random.Random | None = None,
        members: frozenset[str] = SECOND_OPINION_MEMBERS,
    ):
        self._ratings = ratings
        self._members = members
        rng = rng or random.Random()  # nosec B311 - picking a joke, not a secret
        self._general = RemarkBag(GENERAL_REMARKS, rng)
        self._low = RemarkBag(LOW_CONSENSUS_REMARKS, rng)
        self._agreeing = RemarkBag(AGREEING_REMARKS, rng)
        self._not_five = RemarkBag(NOT_FIVE_REMARKS, rng)

    async def add_to(self, activities: Sequence[Activity]) -> list[Activity]:
        return [await self._add(activity) for activity in activities]

    async def _add(self, activity: Activity) -> Activity:
        if activity.username not in self._members or activity.entry.rating is None:
            return activity
        try:
            ratings = await self._ratings.ratings_for(activity.entry.link)
        except RateLimitedError:
            raise
        except Exception:
            # Logged rather than raised: real Activity mustn't wait on a joke.
            logger.exception("Second opinion lookup failed for %s", activity.entry.link)
            ratings = FilmRatings()
        remark = self._remark(activity.entry.rating, ratings.consensus)
        return replace(activity, second_opinion=SecondOpinion(remark=remark, ratings=ratings))

    def _remark(self, rating: float, consensus: float | None) -> str:
        if rating < FIVE_STARS:
            return self._not_five.draw()
        if consensus is not None and consensus <= LOW_CONSENSUS:
            return self._low.draw()
        if consensus is not None and consensus >= AGREEING_CONSENSUS:
            return self._agreeing.draw()
        return self._general.draw()
