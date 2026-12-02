"""Wording for each Job outcome, kept apart from the command plumbing."""

import discord

from discordstuff.jobs.letterboxd.client import PROFILE_URL
from discordstuff.jobs.letterboxd.job import (
    MAX_FOLLOWED_MEMBERS,
    is_valid_username,
    normalise_username,
)
from discordstuff.jobs.letterboxd.models import FollowedMember
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)
from discordstuff.jobs.letterboxd.rate_limits import (
    MAX_REFRESHES_PER_WINDOW,
    REFRESH_WINDOW_WORDING,
)

INVALID_USERNAME_REPLY = "That isn't a Letterboxd username. Use just the name, like `davevis`."


def _name(username: str) -> str:
    return f"**{discord.utils.escape_markdown(username)}**"


def _slow_down(retry_in_seconds: int) -> str:
    return f"Letterboxd asked us to slow down, try again in {retry_in_seconds}s."


def _unreachable(username: str) -> str:
    # Deliberately generic: the actual error goes to ALERT_LIST, not the channel.
    return f"Couldn't reach Letterboxd for {_name(username)}, try again shortly."


def follow_reply(outcome: FollowOutcome) -> str:
    name = _name(outcome.username)
    match outcome.status:
        case FollowStatus.FOLLOWED:
            return f"Followed {name}. Their new Letterboxd activity will be posted in the channel."
        case FollowStatus.INVALID_USERNAME:
            return INVALID_USERNAME_REPLY
        case FollowStatus.ALREADY_FOLLOWED:
            return f"{name} is already followed."
        case FollowStatus.TOO_MANY_MEMBERS:
            return f"{MAX_FOLLOWED_MEMBERS} members are already followed. Unfollow someone first."
        case FollowStatus.NOT_FOUND:
            return f"There's no Letterboxd member called {name}."
        case FollowStatus.BACKING_OFF:
            return _slow_down(outcome.retry_in_seconds)
        case FollowStatus.UNAVAILABLE:
            return _unreachable(outcome.username)


FOLLOW_NOT_ANNOUNCED_NOTE = (
    " Couldn't post the announcement in the channel, but the follow worked; "
    "the bot's admins have been told."
)


def follow_announcement(outcome: FollowOutcome) -> str:
    display = discord.utils.escape_markdown(outcome.display_name or outcome.username)
    return (
        f"Now following **{display}** (`{outcome.username}`) on Letterboxd. "
        "Their new activity will be posted here."
    )


def profile_reply(raw_username: str) -> str | None:
    """A bare link to the member's profile, which Discord previews. None if it
    isn't a plain username. Works for anyone, followed or not, and doesn't
    check the member exists: a wrong name just leads to Letterboxd's 404 page."""
    username = normalise_username(raw_username)
    return PROFILE_URL.format(username=username) if is_valid_username(username) else None


def unfollowed_reply(username: str) -> str:
    return f"Unfollowed {_name(username)} on Letterboxd."


def not_followed_reply(username: str) -> str:
    return f"{_name(username)} isn't followed."


def refresh_reply(outcome: RefreshOutcome) -> str:
    name = _name(outcome.username)
    match outcome.status:
        case RefreshStatus.POSTED:
            noun = "activity" if outcome.posted_count == 1 else "activities"
            return f"Posted {outcome.posted_count} new {noun} for {name}."
        case RefreshStatus.NOTHING_NEW:
            return f"No new activity for {name}."
        case RefreshStatus.NOT_POSTED:
            return (
                f"Found new activity for {name}, but Discord wouldn't accept the post. "
                "The bot's admins have been told."
            )
        case RefreshStatus.NOT_FOLLOWED:
            return f"{name} isn't followed. Follow them with `/follow-letterboxd-member`."
        case RefreshStatus.TOO_MANY_REFRESHES:
            return (
                f"Only {MAX_REFRESHES_PER_WINDOW} refreshes {REFRESH_WINDOW_WORDING}, "
                f"try again in {outcome.retry_in_seconds}s."
            )
        case RefreshStatus.BACKING_OFF:
            return _slow_down(outcome.retry_in_seconds)
        case RefreshStatus.FAILED:
            return _unreachable(outcome.username)


def followed_members_reply(members: list[FollowedMember]) -> str:
    if not members:
        return "Not following anyone on Letterboxd yet."
    lines = [
        f"- {_name(member.username)}" + (" (not found on Letterboxd)" if member.is_flagged else "")
        for member in members
    ]
    return "Following on Letterboxd:\n" + "\n".join(lines)
