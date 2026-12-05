"""What the Job's command-facing operations report back, so the Discord commands
can word each reply without knowing how the Job works."""

from dataclasses import dataclass
from enum import Enum, auto


class FollowStatus(Enum):
    FOLLOWED = auto()
    INVALID_USERNAME = auto()
    ALREADY_FOLLOWED = auto()
    # The Discord user is already linked to another Followed member.
    DISCORD_USER_TAKEN = auto()
    TOO_MANY_MEMBERS = auto()
    NOT_FOUND = auto()
    UNAVAILABLE = auto()
    BACKING_OFF = auto()


@dataclass(frozen=True)
class FollowOutcome:
    """`linked_username` is set for DISCORD_USER_TAKEN: the Followed member the
    Discord user is already linked to."""

    status: FollowStatus
    username: str
    discord_user_id: int
    display_name: str | None = None
    retry_in_seconds: int = 0
    linked_username: str | None = None


class RefreshStatus(Enum):
    POSTED = auto()
    NOTHING_NEW = auto()
    # Found new Activity, but Discord refused every post of it.
    NOT_POSTED = auto()
    # The Discord user isn't linked to any Followed member.
    NOT_LINKED = auto()
    # Over the server-wide cap on commands' Letterboxd requests.
    TOO_MANY_LOOKUPS = auto()
    BACKING_OFF = auto()
    FAILED = auto()


@dataclass(frozen=True)
class RefreshOutcome:
    status: RefreshStatus
    discord_user_id: int
    posted_count: int = 0
    retry_in_seconds: int = 0
