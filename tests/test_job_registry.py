import pytest

from discordstuff.job_registry import JOB_BUILDERS, check_enabled_jobs
from discordstuff.jobs.cineplex.job import CineplexJob
from discordstuff.jobs.japan_flights.job import JapanFlightsJob
from discordstuff.jobs.letterboxd.job import LetterboxdJob

pytestmark = pytest.mark.unit


def test_every_job_is_known_by_its_own_name() -> None:
    assert list(JOB_BUILDERS) == [CineplexJob.name, LetterboxdJob.name, JapanFlightsJob.name]


def test_every_known_job_can_be_enabled() -> None:
    check_enabled_jobs(frozenset({"cineplex", "letterboxd", "japan-flights"}))
    check_enabled_jobs(frozenset())


def test_an_unknown_job_name_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown job names japan_flights"):
        check_enabled_jobs(frozenset({"cineplex", "japan_flights"}))
