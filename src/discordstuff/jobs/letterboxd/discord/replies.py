"""Wording for each Job outcome, kept apart from the command plumbing."""

import discord

from discordstuff.jobs.letterboxd.client import PROFILE_URL
from discordstuff.jobs.letterboxd.job import MAX_FOLLOWED_MEMBERS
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
NOT_ADMIN_REPLY = "Only the bot's admins can follow and unfollow Letterboxd members."
BOT_USER_REPLY = "That's a bot. Link the Letterboxd member to a person instead."


def _name(username: str) -> str:
    return f"**{discord.utils.escape_markdown(username)}**"


def _mention(discord_user_id: int) -> str:
    """Renders as the user's name. Replies carrying one are sent with mentions
    turned off, so nobody is pinged."""
    return f"<@{discord_user_id}>"


def _slow_down(retry_in_seconds: int) -> str:
    return f"Letterboxd asked us to slow down, try again in {retry_in_seconds}s."


def _unreachable(who: str) -> str:
    # Deliberately generic: the actual error goes to ALERT_LIST, not the channel.
    return f"Couldn't reach Letterboxd for {who}, try again shortly."


def follow_reply(outcome: FollowOutcome) -> str:
    name = _name(outcome.username)
    user = _mention(outcome.discord_user_id)
    match outcome.status:
        case FollowStatus.FOLLOWED:
            return (
                f"Followed {name} for {user}. Their new Letterboxd activity will be posted "
                "in the channel."
            )
        case FollowStatus.INVALID_USERNAME:
            return INVALID_USERNAME_REPLY
        case FollowStatus.ALREADY_FOLLOWED:
            return f"{name} is already followed."
        case FollowStatus.DISCORD_USER_TAKEN:
            return (
                f"{user} is already linked to {_name(outcome.linked_username or '')}. "
                "Unfollow them first."
            )
        case FollowStatus.TOO_MANY_MEMBERS:
            return f"{MAX_FOLLOWED_MEMBERS} members are already followed. Unfollow someone first."
        case FollowStatus.NOT_FOUND:
            return f"There's no Letterboxd member called {name}."
        case FollowStatus.BACKING_OFF:
            return _slow_down(outcome.retry_in_seconds)
        case FollowStatus.UNAVAILABLE:
            return _unreachable(name)


def not_announced_note(action: str) -> str:
    """Added to a private reply when the change worked but its channel
    announcement couldn't be posted, e.g. `action="follow"`."""
    return (
        f" Couldn't post the announcement in the channel, but the {action} worked; "
        "the bot's admins have been told."
    )


def follow_announcement(outcome: FollowOutcome) -> str:
    display = discord.utils.escape_markdown(outcome.display_name or outcome.username)
    return (
        f"Now following {_mention(outcome.discord_user_id)} on Letterboxd as **{display}** "
        f"(`{outcome.username}`). Their new activity will be posted here."
    )


def unfollow_announcement(username: str, discord_user_id: int) -> str:
    return (
        f"Stopped following {_mention(discord_user_id)} (`{username}`) on Letterboxd. "
        "Their activity won't be posted here any more."
    )


def profile_reply(username: str) -> str:
    """A bare link to a Followed member's profile, which Discord previews."""
    return PROFILE_URL.format(username=username)


def unfollowed_reply(username: str, discord_user_id: int) -> str:
    return f"Unfollowed {_name(username)} ({_mention(discord_user_id)}) on Letterboxd."


def not_linked_reply(discord_user_id: int) -> str:
    return f"{_mention(discord_user_id)} isn't linked to a followed Letterboxd member."


def refresh_reply(outcome: RefreshOutcome) -> str:
    who = _mention(outcome.discord_user_id)
    match outcome.status:
        case RefreshStatus.POSTED:
            noun = "activity" if outcome.posted_count == 1 else "activities"
            return f"Posted {outcome.posted_count} new {noun} for {who}."
        case RefreshStatus.NOTHING_NEW:
            return f"No new activity for {who}."
        case RefreshStatus.NOT_POSTED:
            return (
                f"Found new activity for {who}, but Discord wouldn't accept the post. "
                "The bot's admins have been told."
            )
        case RefreshStatus.NOT_LINKED:
            return (
                f"{not_linked_reply(outcome.discord_user_id)} An admin can link them with "
                "`/follow-letterboxd-member`."
            )
        case RefreshStatus.TOO_MANY_REFRESHES:
            return (
                f"Only {MAX_REFRESHES_PER_WINDOW} refreshes {REFRESH_WINDOW_WORDING}, "
                f"try again in {outcome.retry_in_seconds}s."
            )
        case RefreshStatus.BACKING_OFF:
            return _slow_down(outcome.retry_in_seconds)
        case RefreshStatus.FAILED:
            return _unreachable(who)


def followed_members_reply(members: list[FollowedMember]) -> str:
    if not members:
        return "Not following anyone on Letterboxd yet."
    lines = [
        f"- {_name(member.username)} ({_mention(member.discord_user_id)})"
        + (" (not found on Letterboxd)" if member.is_flagged else "")
        for member in members
    ]
    return "Following on Letterboxd:\n" + "\n".join(lines)
