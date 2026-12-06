from dataclasses import replace
from datetime import date, timedelta

import discord

from discordstuff.jobs.letterboxd.discord.messages import (
    MAX_TITLE_LENGTH,
    ActivityMessage,
    build_activity_messages,
)
from discordstuff.jobs.letterboxd.models import Activity
from tests.jobs.letterboxd.fakes import T0, entry

POSTER = "https://a.ltrbxd.com/poster.jpg"


def _activity(
    username: str,
    entry_id: int,
    *,
    member_name: str,
    film_title: str = "Past Lives",
    hours: int = 1,
    **changes,
) -> Activity:
    base = entry(
        entry_id,
        member_name=member_name,
        film_title=film_title,
        published_at=T0 + timedelta(hours=hours),
    )
    return Activity(username, replace(base, **changes))


def _sent(messages: list[ActivityMessage]) -> list[dict]:
    return [message.to_send_kwargs() for message in messages]


def _embeds(messages: list[ActivityMessage]) -> list[discord.Embed]:
    return [embed for message in _sent(messages) for embed in message["embeds"]]


def test_only_the_mentions_go_above_the_embeds():
    [message] = _sent(
        build_activity_messages(
            [_activity("alex", 1, member_name="Alex Example")], letterboxd_subscriber_ids=[111, 222]
        )
    )

    assert message["content"] == "<@111> <@222>"
    assert len(message["embeds"]) == 1


def test_with_no_letterboxd_subscribers_the_embeds_post_without_mentions():
    [message] = _sent(build_activity_messages([_activity("alex", 1, member_name="Alex")], []))

    assert "content" not in message
    assert len(message["embeds"]) == 1


def test_each_activity_is_its_own_embed_members_alphabetical_oldest_first():
    activities = [
        _activity("sam", 5, member_name="Sam Sample", hours=1),
        _activity("alex", 2, member_name="Alex Example", film_title="Newer", hours=3),
        _activity("alex", 1, member_name="Alex Example", film_title="Older", hours=2),
    ]

    embeds = _embeds(build_activity_messages(activities, []))

    assert [(e.author.name, e.title) for e in embeds] == [
        ("Alex Example watched", "Older (2023)"),
        ("Alex Example watched", "Newer (2023)"),
        ("Sam Sample watched", "Past Lives (2023)"),
    ]


def test_an_embed_reads_member_and_kind_then_film_then_date_then_stars():
    activity = _activity(
        "alex",
        1,
        member_name="Alex Example",
        rating=4.5,
        watched_date=date(2026, 11, 29),
        poster_url=POSTER,
    )

    [embed] = _embeds(build_activity_messages([activity], []))

    assert embed.author.name == "Alex Example watched"
    assert embed.author.url == "https://letterboxd.com/alex/"
    assert embed.title == "Past Lives (2023)"
    assert embed.url == "https://letterboxd.com/alex/film/1/"
    assert embed.description == "Nov 29 2026\n\n⭐⭐⭐⭐½"
    assert embed.thumbnail.url == POSTER
    assert embed.footer.text is None


def test_kind_wording_puts_reviewed_ahead_of_rewatched():
    activities = [
        _activity("alex", 1, member_name="Alex", rewatch=True, watched_date=date(2026, 11, 4)),
        _activity("alex", 2, member_name="Alex", rewatch=True, reviewed=True, hours=2),
    ]

    rewatched, reviewed = _embeds(build_activity_messages(activities, []))

    assert rewatched.author.name == "Alex rewatched"
    assert reviewed.author.name == "Alex reviewed"
    assert rewatched.description == "Nov 4 2026\n\n⭐⭐⭐⭐"
    # No watched date, so only the stars.
    assert reviewed.description == "⭐⭐⭐⭐"


def test_a_liked_entry_has_a_heart_beside_its_stars():
    activity = _activity(
        "alex", 1, member_name="Alex", rating=3.5, liked=True, watched_date=date(2026, 12, 5)
    )

    [embed] = _embeds(build_activity_messages([activity], []))

    assert embed.description == "Dec 5 2026\n\n⭐⭐⭐½ ❤️"


def test_a_liked_unrated_entry_has_just_the_heart():
    activity = _activity("alex", 1, member_name="Alex", rating=None, liked=True)

    [embed] = _embeds(build_activity_messages([activity], []))

    assert embed.description == "❤️"


def test_an_unrated_entry_without_a_poster_or_year_has_no_stars_or_thumbnail():
    activity = _activity("alex", 1, member_name="Alex", rating=None, film_year=None)

    [embed] = _embeds(build_activity_messages([activity], []))

    assert embed.title == "Past Lives"
    # No watched date and no rating leaves nothing under the title.
    assert embed.description is None
    assert embed.thumbnail.url is None


def test_markdown_in_film_names_is_escaped():
    activity = _activity("alex", 1, member_name="under_score", film_title="*batteries*")

    [embed] = _embeds(build_activity_messages([activity], []))

    assert embed.title == "\\*batteries\\* (2023)"
    # Author names never render markdown, so they're left as they are.
    assert embed.author.name == "under_score watched"


def test_more_than_ten_activities_continue_in_another_message_mentioning_once():
    activities = [_activity("alex", n, member_name="Alex", hours=n) for n in range(12)]

    first_message, second_message = build_activity_messages(
        activities, letterboxd_subscriber_ids=[111]
    )
    first, second = _sent([first_message, second_message])

    # Each message knows its Activity, so each can be recorded once it posts.
    assert [a.entry.entry_id for a in first_message.activities] == list(range(10))
    assert [a.entry.entry_id for a in second_message.activities] == [10, 11]
    # Discord allows at most 10 embeds per message.
    assert len(first["embeds"]) == 10
    assert len(second["embeds"]) == 2
    assert first["content"].startswith("<@111>")
    assert "content" not in second


def test_text_over_discords_embed_limits_is_shortened_so_the_post_is_not_refused():
    activity = _activity("alex", 1, member_name="M" * 300, film_title="F" * 300)

    [embed] = _embeds(build_activity_messages([activity], []))

    assert len(embed.title) == MAX_TITLE_LENGTH
    assert embed.title.endswith("…")
    assert len(embed.author.name) == 256


def test_no_activity_means_no_messages():
    assert build_activity_messages([], [111]) == []


def test_the_author_line_uses_the_linked_members_server_nickname_when_known():
    named = replace(_activity("alex", 1, member_name="Alex Example"), discord_name="Ally")
    unnamed = _activity("sam", 2, member_name="Sam Sample")

    embeds = _embeds(build_activity_messages([named, unnamed], []))

    assert [embed.author.name for embed in embeds] == ["Ally watched", "Sam Sample watched"]
    # The link still goes to their Letterboxd profile.
    assert embeds[0].author.url == "https://letterboxd.com/alex/"


def test_members_are_ordered_by_the_name_shown_on_their_cards():
    zed = replace(_activity("alex", 1, member_name="Alex Example"), discord_name="Zed")
    sam = _activity("sam", 2, member_name="Sam Sample")

    embeds = _embeds(build_activity_messages([zed, sam], []))

    assert [embed.author.name for embed in embeds] == ["Sam Sample watched", "Zed watched"]
