"""Wording for each Job outcome, kept apart from the command plumbing."""

import discord

from discordstuff.jobs.letterboxd.models import FollowedMember
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)
from discordstuff.jobs.letterboxd.rate_limits import MAX_REFRESHES_PER_WINDOW


def _name(username: str) -> str:
    return f"**{discord.utils.escape_markdown(username)}**"


def follow_reply(outcome: FollowOutcome) -> str:
    name = _name(outcome.username)
    match outcome.status:
        case FollowStatus.FOLLOWED:
            return f"Followed {name}. Their new diary entries will be posted in the channel."
        case FollowStatus.INVALID_USERNAME:
            return "That isn't a Letterboxd username. Use just the name, like `davevis`."
        case FollowStatus.ALREADY_FOLLOWED:
            return f"{name} is already followed."
        case FollowStatus.TOO_MANY_MEMBERS:
            return "25 members are already followed. Unfollow someone first."
        case FollowStatus.NOT_FOUND:
            return f"There's no Letterboxd member called {name}."
        case FollowStatus.BACKING_OFF:
            return f"Letterboxd asked us to slow down, try again in {outcome.retry_in_seconds}s."
        case FollowStatus.UNAVAILABLE:
            return f"Couldn't reach Letterboxd for {name}, try again shortly."


def follow_announcement(outcome: FollowOutcome) -> str:
    display = discord.utils.escape_markdown(outcome.display_name or outcome.username)
    return (
        f"Now following **{display}** (`{outcome.username}`) on Letterboxd. "
        "New diary entries will be posted here."
    )


def refresh_reply(outcome: RefreshOutcome) -> str:
    name = _name(outcome.username)
    match outcome.status:
        case RefreshStatus.POSTED:
            plural = "entry" if outcome.posted_count == 1 else "entries"
            return f"Posted {outcome.posted_count} new {plural} for {name}."
        case RefreshStatus.NOTHING_NEW:
            return f"No new diary entries for {name}."
        case RefreshStatus.NOT_FOLLOWED:
            return f"{name} isn't followed. Follow them with `/follow-letterboxd-member`."
        case RefreshStatus.TOO_MANY_REFRESHES:
            return (
                f"Only {MAX_REFRESHES_PER_WINDOW} refreshes a minute, "
                f"try again in {outcome.retry_in_seconds}s."
            )
        case RefreshStatus.BACKING_OFF:
            return f"Letterboxd asked us to slow down, try again in {outcome.retry_in_seconds}s."
        case RefreshStatus.FAILED:
            return f"Couldn't reach Letterboxd for {name}, try again shortly."


def followed_members_reply(members: list[FollowedMember]) -> str:
    if not members:
        return "Not following anyone on Letterboxd yet."
    lines = [
        f"- {_name(member.username)}" + (" (not found on Letterboxd)" if member.is_flagged else "")
        for member in members
    ]
    return "Following on Letterboxd:\n" + "\n".join(lines)
