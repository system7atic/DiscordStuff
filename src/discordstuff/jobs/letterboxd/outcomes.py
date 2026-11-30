"""What the Job's command-facing operations report back, so the Discord commands
can word each reply without knowing how the Job works."""

from dataclasses import dataclass
from enum import Enum, auto


class FollowStatus(Enum):
    FOLLOWED = auto()
    INVALID_USERNAME = auto()
    ALREADY_FOLLOWED = auto()
    TOO_MANY_MEMBERS = auto()
    NOT_FOUND = auto()
    UNAVAILABLE = auto()
    BACKING_OFF = auto()


@dataclass(frozen=True)
class FollowOutcome:
    status: FollowStatus
    username: str
    display_name: str | None = None
    retry_in_seconds: int = 0


class RefreshStatus(Enum):
    POSTED = auto()
    NOTHING_NEW = auto()
    # Found new Activity, but Discord refused every post of it.
    NOT_POSTED = auto()
    NOT_FOLLOWED = auto()
    TOO_MANY_REFRESHES = auto()
    BACKING_OFF = auto()
    FAILED = auto()


@dataclass(frozen=True)
class RefreshOutcome:
    status: RefreshStatus
    username: str
    posted_count: int = 0
    retry_in_seconds: int = 0
