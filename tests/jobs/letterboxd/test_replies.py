from discordstuff.jobs.letterboxd.discord.replies import (
    INVALID_USERNAME_REPLY,
    follow_reply,
    not_followed_reply,
    profile_reply,
    refresh_reply,
    unfollowed_reply,
)
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)


def test_a_failed_refresh_reply_is_generic_with_no_error_detail():
    reply = refresh_reply(RefreshOutcome(RefreshStatus.FAILED, "alex"))

    assert reply == "Couldn't reach Letterboxd for **alex**, try again shortly."


def test_refresh_replies_report_what_was_posted():
    assert refresh_reply(RefreshOutcome(RefreshStatus.POSTED, "alex", posted_count=1)) == (
        "Posted 1 new activity for **alex**."
    )
    assert refresh_reply(RefreshOutcome(RefreshStatus.POSTED, "alex", posted_count=3)) == (
        "Posted 3 new activities for **alex**."
    )
    assert refresh_reply(RefreshOutcome(RefreshStatus.NOTHING_NEW, "alex")) == (
        "No new activity for **alex**."
    )
    assert "Discord wouldn't accept" in refresh_reply(
        RefreshOutcome(RefreshStatus.NOT_POSTED, "alex")
    )


def test_the_refresh_cap_reply_states_the_limit_and_the_wait():
    reply = refresh_reply(
        RefreshOutcome(RefreshStatus.TOO_MANY_REFRESHES, "alex", retry_in_seconds=23)
    )

    assert reply == "Only 100 refreshes a minute, try again in 23s."


def test_a_rate_limited_follow_or_refresh_says_when_to_retry():
    expected = "Letterboxd asked us to slow down, try again in 90s."

    assert (
        refresh_reply(RefreshOutcome(RefreshStatus.BACKING_OFF, "alex", retry_in_seconds=90))
        == expected
    )
    assert (
        follow_reply(FollowOutcome(FollowStatus.BACKING_OFF, "alex", retry_in_seconds=90))
        == expected
    )


def test_the_follow_cap_reply_states_the_limit():
    reply = follow_reply(FollowOutcome(FollowStatus.TOO_MANY_MEMBERS, "alex"))

    assert reply == "25 members are already followed. Unfollow someone first."


def test_unfollow_replies_escape_the_username():
    assert unfollowed_reply("under_score") == "Unfollowed **under\\_score** on Letterboxd."
    assert not_followed_reply("under_score") == "**under\\_score** isn't followed."


def test_a_profile_reply_is_the_members_letterboxd_page_so_discord_previews_it():
    assert profile_reply("  DaveVis ") == "https://letterboxd.com/davevis/"


def test_a_profile_reply_rejects_anything_but_a_plain_username():
    assert profile_reply("letterboxd.com/davevis") is None
    assert profile_reply("dave vis") is None


def test_follow_and_profile_share_the_invalid_username_reply():
    reply = follow_reply(FollowOutcome(FollowStatus.INVALID_USERNAME, "dave vis"))

    assert reply == INVALID_USERNAME_REPLY


def test_the_refresh_window_wording_follows_the_window():
    from datetime import timedelta

    from discordstuff.jobs.letterboxd.rate_limits import describe_window

    assert describe_window(timedelta(minutes=1)) == "a minute"
    assert describe_window(timedelta(minutes=5)) == "every 5 minutes"
    assert describe_window(timedelta(seconds=90)) == "every 90 seconds"
