from datetime import UTC, datetime

from discordstuff.jobs.letterboxd.discord.replies import (
    INVALID_USERNAME_REPLY,
    follow_announcement,
    follow_reply,
    followed_members_reply,
    not_announced_note,
    not_linked_reply,
    profile_reply,
    refresh_reply,
    unfollow_announcement,
    unfollowed_reply,
)
from discordstuff.jobs.letterboxd.models import FollowedMember
from discordstuff.jobs.letterboxd.outcomes import (
    FollowOutcome,
    FollowStatus,
    RefreshOutcome,
    RefreshStatus,
)

ALEX = 333


def test_a_failed_refresh_reply_is_generic_with_no_error_detail():
    reply = refresh_reply(RefreshOutcome(RefreshStatus.FAILED, ALEX))

    assert reply == "Couldn't reach Letterboxd for <@333>, try again shortly."


def test_refresh_replies_report_what_was_posted():
    assert refresh_reply(RefreshOutcome(RefreshStatus.POSTED, ALEX, posted_count=1)) == (
        "Posted 1 new activity for <@333>."
    )
    assert refresh_reply(RefreshOutcome(RefreshStatus.POSTED, ALEX, posted_count=3)) == (
        "Posted 3 new activities for <@333>."
    )
    assert refresh_reply(RefreshOutcome(RefreshStatus.NOTHING_NEW, ALEX)) == (
        "No new activity for <@333>."
    )
    assert "Discord wouldn't accept" in refresh_reply(
        RefreshOutcome(RefreshStatus.NOT_POSTED, ALEX)
    )


def test_refreshing_an_unlinked_discord_user_says_an_admin_can_link_them():
    reply = refresh_reply(RefreshOutcome(RefreshStatus.NOT_LINKED, ALEX))

    assert reply == (
        "<@333> isn't linked to a followed Letterboxd member. An admin can link them with "
        "`/follow-letterboxd-member`."
    )


def test_the_refresh_cap_reply_states_the_limit_and_the_wait():
    reply = refresh_reply(RefreshOutcome(RefreshStatus.TOO_MANY_LOOKUPS, ALEX, retry_in_seconds=23))

    assert reply == "The bot's Letterboxd lookups are limited to 100 a minute, try again in 23s."


def test_a_rate_limited_follow_or_refresh_says_when_to_retry():
    expected = "Letterboxd asked us to slow down, try again in 90s."

    assert (
        refresh_reply(RefreshOutcome(RefreshStatus.BACKING_OFF, ALEX, retry_in_seconds=90))
        == expected
    )
    assert (
        follow_reply(FollowOutcome(FollowStatus.BACKING_OFF, "alex", ALEX, retry_in_seconds=90))
        == expected
    )


def test_the_follow_cap_reply_states_the_limit():
    reply = follow_reply(FollowOutcome(FollowStatus.TOO_MANY_MEMBERS, "alex", ALEX))

    assert reply == "25 members are already followed. Unfollow someone first."


def test_unfollow_replies_escape_the_username_and_name_the_discord_user():
    assert unfollowed_reply("under_score", ALEX) == (
        "Unfollowed **under\\_score** (<@333>) on Letterboxd."
    )
    assert not_linked_reply(ALEX) == "<@333> isn't linked to a followed Letterboxd member."


def test_a_follow_of_an_already_linked_discord_user_names_their_account():
    reply = follow_reply(
        FollowOutcome(FollowStatus.DISCORD_USER_TAKEN, "alex_alt", ALEX, linked_username="alex")
    )

    assert reply == "<@333> is already linked to **alex**. Unfollow them first."


def test_the_follow_announcement_names_the_discord_user_and_the_account():
    announcement = follow_announcement(
        FollowOutcome(FollowStatus.FOLLOWED, "alex", ALEX, display_name="Alex Example")
    )

    assert announcement == (
        "Now following <@333> on Letterboxd as **Alex Example** (`alex`). "
        "Their new activity will be posted here."
    )


def test_the_followed_list_shows_each_members_discord_user():
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    members = [
        FollowedMember("alex", ALEX, t0, t0),
        FollowedMember("sam", 444, t0, t0, flagged_at=t0),
    ]

    assert followed_members_reply(members) == (
        "Following on Letterboxd:\n- **alex** (<@333>)\n- **sam** (<@444>) (not found on Letterboxd)"
    )


def test_a_profile_reply_is_the_members_letterboxd_page_so_discord_previews_it():
    assert profile_reply("davevis") == "https://letterboxd.com/davevis/"


def test_the_unfollow_announcement_names_the_discord_user_and_the_member():
    assert unfollow_announcement("alex", ALEX) == (
        "Stopped following <@333> (`alex`) on Letterboxd. "
        "Their activity won't be posted here any more."
    )


def test_the_not_announced_note_names_what_worked():
    assert not_announced_note("unfollow") == (
        " Couldn't post the announcement in the channel, but the unfollow worked; "
        "the bot's admins have been told."
    )


def test_an_invalid_username_follow_gets_the_invalid_username_reply():
    reply = follow_reply(FollowOutcome(FollowStatus.INVALID_USERNAME, "dave vis", ALEX))

    assert reply == INVALID_USERNAME_REPLY


def test_the_refresh_window_wording_follows_the_window():
    from datetime import timedelta

    from discordstuff.jobs.letterboxd.rate_limits import describe_window

    assert describe_window(timedelta(minutes=1)) == "a minute"
    assert describe_window(timedelta(minutes=5)) == "every 5 minutes"
    assert describe_window(timedelta(seconds=90)) == "every 90 seconds"


def test_film_replies():
    from discordstuff.jobs.letterboxd.discord.replies import film_reply
    from discordstuff.jobs.letterboxd.film_search import (
        FilmMatch,
        FilmOutcome,
        FilmQuery,
        FilmStatus,
    )

    dune = FilmQuery("dune")
    match = FilmMatch("Dune", "2021", "tt1160419")
    found = FilmOutcome(FilmStatus.FOUND, match, "https://letterboxd.com/film/dune-2021/")

    assert film_reply(found, dune) == "https://letterboxd.com/film/dune-2021/"
    assert film_reply(FilmOutcome(FilmStatus.NOT_FOUND), FilmQuery("dnue", 2021)) == (
        "Couldn't find a film called **dnue (2021)**. Check the spelling, or try part of the title."
    )
    assert film_reply(FilmOutcome(FilmStatus.TOO_VAGUE), FilmQuery("a")) == (
        "**a** matches too many films. Add more of the title, or the year."
    )
    assert film_reply(FilmOutcome(FilmStatus.NOT_ON_LETTERBOXD, match), dune) == (
        "Found **Dune (2021)**, but Letterboxd doesn't have a page for it."
    )
    assert film_reply(FilmOutcome(FilmStatus.BACKING_OFF, retry_in_seconds=30), dune) == (
        "Letterboxd asked us to slow down, try again in 30s."
    )
    assert film_reply(FilmOutcome(FilmStatus.UNAVAILABLE), dune) == (
        "Couldn't look that film up right now, try again shortly."
    )
    assert film_reply(FilmOutcome(FilmStatus.UNAVAILABLE, admins_told=True), dune) == (
        "Film lookups aren't working right now. The bot's admins have been told."
    )
    assert film_reply(FilmOutcome(FilmStatus.TOO_MANY_LOOKUPS, retry_in_seconds=9), dune) == (
        "The bot's Letterboxd lookups are limited to 100 a minute, try again in 9s."
    )
