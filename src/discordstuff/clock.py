"""The real clock, for Jobs that take a `clock` so tests can control time."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)
