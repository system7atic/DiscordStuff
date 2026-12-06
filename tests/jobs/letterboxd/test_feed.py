from datetime import UTC, date, datetime

import pytest

from discordstuff.jobs.letterboxd.feed import FeedParseError, parse_feed
from discordstuff.jobs.letterboxd.models import FeedEntry
from tests.jobs.letterboxd.feed_fixtures import POSTER_URL, diary_item, feed, list_item


def test_parses_a_watched_diary_entry():
    [entry] = parse_feed(feed(diary_item()))

    assert entry == FeedEntry(
        entry_id=1001,
        reviewed=False,
        member_name="Alex Example",
        film_title="Past Lives",
        film_year=2023,
        rating=4.5,
        rewatch=False,
        liked=False,
        watched_date=date(2026, 11, 29),
        poster_url=POSTER_URL,
        link="https://letterboxd.com/alexexample/film/past-lives/",
        published_at=datetime(2026, 11, 29, 22, 36, 44, tzinfo=UTC),
    )


def test_ignores_lists():
    entries = parse_feed(feed(list_item(), diary_item(entry_id=1002)))

    assert [entry.entry_id for entry in entries] == [1002]


def test_reads_a_review_with_no_rating_watched_date_or_poster():
    [entry] = parse_feed(
        feed(
            diary_item(kind="review", rating=None, watched_date=None, poster=False, body="Loved it")
        )
    )

    assert entry.reviewed is True
    assert entry.rating is None
    assert entry.watched_date is None
    assert entry.poster_url is None


@pytest.mark.parametrize(
    "body",
    [
        b"<html>Just a moment...</html>",
        b"not xml at all",
        feed(diary_item().replace("<dc:creator>Alex Example</dc:creator>", "")),
        feed(diary_item(pub_date="not a date")),
        feed(diary_item(pub_date="Mon, 30 Nov 2026 11:36:44")),
        b"<?xml version='1.0'?><feed></feed>",
    ],
    ids=[
        "challenge-page",
        "not-xml",
        "only-entry-missing-creator",
        "only-entry-bad-pub-date",
        "only-entry-pub-date-without-offset",
        "not-rss",
    ],
)
def test_an_unreadable_feed_raises_feed_parse_error(body):
    with pytest.raises(FeedParseError):
        parse_feed(body)


def test_reads_a_rewatch():
    [entry] = parse_feed(feed(diary_item(rewatch="Yes")))

    assert entry.rewatch is True


def test_reads_a_like():
    [entry] = parse_feed(feed(diary_item(like="Yes")))

    assert entry.liked is True


def test_an_entry_without_a_like_field_is_not_liked():
    item = diary_item().replace("<letterboxd:memberLike>No</letterboxd:memberLike>", "")

    [entry] = parse_feed(feed(item))

    assert entry.liked is False


def test_one_unreadable_diary_entry_is_skipped_and_the_rest_still_read():
    broken = diary_item(entry_id=1001).replace("<dc:creator>Alex Example</dc:creator>", "")

    entries = parse_feed(feed(broken, diary_item(entry_id=1002)))

    assert [entry.entry_id for entry in entries] == [1002]


def test_a_feed_where_no_diary_entry_can_be_read_raises_rather_than_looking_empty():
    broken = [diary_item(entry_id=n, pub_date="not a date") for n in (1001, 1002)]

    with pytest.raises(FeedParseError, match="no Diary entry could be read"):
        parse_feed(feed(list_item(), *broken))


def test_a_diary_entry_whose_link_is_not_a_web_url_is_skipped():
    bad_link = diary_item(entry_id=1001).replace(
        "<link>https://letterboxd.com/alexexample/film/past-lives/</link>",
        "<link>javascript:alert(1)</link>",
    )

    entries = parse_feed(feed(bad_link, diary_item(entry_id=1002)))

    assert [entry.entry_id for entry in entries] == [1002]


def test_a_poster_that_is_not_a_web_url_is_dropped():
    item = diary_item().replace(POSTER_URL, "data:image/png;base64,AAAA")

    [entry] = parse_feed(feed(item))

    assert entry.poster_url is None


def test_a_renamed_guid_format_fails_loudly_rather_than_looking_like_an_empty_feed():
    renamed = [
        diary_item(entry_id=n).replace(f"letterboxd-watch-{n}", f"letterboxd-diary-{n}")
        for n in (1001, 1002)
    ]

    with pytest.raises(FeedParseError, match="unrecognised guid"):
        parse_feed(feed(list_item(), *renamed))


def test_an_unrecognised_item_alongside_readable_entries_is_ignored():
    odd = diary_item(entry_id=1001).replace("letterboxd-watch-1001", "letterboxd-story-1001")

    entries = parse_feed(feed(odd, diary_item(entry_id=1002)))

    assert [entry.entry_id for entry in entries] == [1002]


def test_a_feed_of_only_lists_is_a_valid_empty_feed():
    assert parse_feed(feed(list_item())) == []
