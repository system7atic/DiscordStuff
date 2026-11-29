from dataclasses import replace
from datetime import date, timedelta

import discord

from discordstuff.jobs.letterboxd.discord.messages import build_activity_messages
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


def _cards(messages: list[dict]) -> list[discord.ui.Container]:
    containers = []
    for message in messages:
        [container] = message["view"].children
        containers.append(container)
    return containers


def test_mentions_go_in_their_own_message_ahead_of_the_card():
    activity = _activity("alex", 1, member_name="Alex Example")

    mention, card = build_activity_messages([activity], letterboxd_subscriber_ids=[111, 222])

    assert mention == {"content": "<@111> <@222> **New Letterboxd activity**"}
    assert isinstance(card["view"], discord.ui.LayoutView)


def test_with_no_letterboxd_subscribers_the_card_still_posts_without_a_mention_message():
    messages = build_activity_messages([_activity("alex", 1, member_name="Alex")], [])

    assert [list(message) for message in messages] == [["view"]]


def test_one_card_groups_members_alphabetically_with_activity_oldest_first():
    activities = [
        _activity("sam", 5, member_name="Sam Sample", hours=1),
        _activity("alex", 2, member_name="Alex Example", film_title="Newer", hours=3),
        _activity("alex", 1, member_name="Alex Example", film_title="Older", hours=2),
    ]

    [card] = _cards(build_activity_messages(activities, []))

    alex_heading, older, newer, separator, sam_heading, sam_entry = card.children
    assert alex_heading.content == "**Alex Example**"
    assert older.content.startswith("[Older (2023)]")
    assert newer.content.startswith("[Newer (2023)]")
    assert isinstance(separator, discord.ui.Separator)
    assert sam_heading.content == "**Sam Sample**"
    assert sam_entry.content.startswith("[Past Lives (2023)]")


def test_an_activity_shows_film_link_stars_kind_date_and_poster():
    activity = _activity(
        "alex",
        1,
        member_name="Alex",
        rating=4.5,
        watched_date=date(2026, 11, 29),
        poster_url=POSTER,
    )

    [card] = _cards(build_activity_messages([activity], []))

    _, section = card.children
    title, detail = section.children
    assert title.content == "[Past Lives (2023)](https://letterboxd.com/alex/film/1/) ★★★★½"
    assert detail.content == "Watched · 29 Nov 2026"
    assert section.accessory.media.url == POSTER


def test_kind_wording_puts_reviewed_ahead_of_rewatched():
    activities = [
        _activity("alex", 1, member_name="Alex", rewatch=True, watched_date=date(2026, 11, 4)),
        _activity("alex", 2, member_name="Alex", rewatch=True, reviewed=True, hours=2),
    ]

    [card] = _cards(build_activity_messages(activities, []))

    _, rewatched, reviewed = card.children
    assert rewatched.content.endswith("\nRewatched · 4 Nov 2026")
    assert reviewed.content.endswith("\nReviewed")


def test_an_unrated_entry_without_a_poster_or_year_is_plain_text_without_stars():
    activity = _activity("alex", 1, member_name="Alex", rating=None, film_year=None)

    [card] = _cards(build_activity_messages([activity], []))

    _, text = card.children
    assert isinstance(text, discord.ui.TextDisplay)
    assert text.content == "[Past Lives](https://letterboxd.com/alex/film/1/)\nWatched"


def test_markdown_in_film_and_member_names_is_escaped():
    activity = _activity(
        "alex", 1, member_name="under_score", film_title="*batteries* [REC]", rating=None
    )

    [card] = _cards(build_activity_messages([activity], []))

    heading, text = card.children
    assert heading.content == "**under\\_score**"
    assert text.content.startswith("[\\*batteries\\* \\[REC\\] (2023)](")


def test_a_card_over_discords_component_limit_continues_between_activities():
    activities = [
        _activity("alex", n, member_name="Alex", poster_url=POSTER, hours=n) for n in range(12)
    ]

    first, second = _cards(build_activity_messages(activities, []))

    # 40 components: the container, a heading, and 9 posters at 4 each.
    assert first.children[0].content == "**Alex**"
    assert len(first.children) == 1 + 9
    assert second.children[0].content == "**Alex** (continued)"
    assert len(second.children) == 1 + 3
    assert all(_component_count(card) <= 40 for card in (first, second))


def test_a_new_member_that_would_overflow_starts_the_next_card():
    activities = [
        # 38 components, leaving too little room for a separator, heading and poster.
        *(_activity("alex", n, member_name="Alex", poster_url=POSTER, hours=n) for n in range(9)),
        _activity("sam", 99, member_name="Sam", poster_url=POSTER),
    ]

    first, second = _cards(build_activity_messages(activities, []))

    assert first.children[0].content == "**Alex**"
    assert len(first.children) == 1 + 9
    assert second.children[0].content == "**Sam**"


def _component_count(item) -> int:
    children = list(getattr(item, "children", []))
    accessory = getattr(item, "accessory", None)
    return 1 + sum(_component_count(child) for child in children) + (1 if accessory else 0)
