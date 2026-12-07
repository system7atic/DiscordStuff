from datetime import datetime, timedelta, timezone

import pytest

from discordstuff.jobs.japan_flights.feeds import FeedParseError, parse_feed
from discordstuff.jobs.japan_flights.models import DealSite
from tests.jobs.japan_flights.fixtures import atom, rfd_entry, yvr_entry

pytestmark = pytest.mark.unit


def test_an_rfd_post_is_identified_and_linked_by_its_post_id() -> None:
    body = atom(
        rfd_entry(
            2835714,
            'LG 65" G6 - $2518.19',
            content="<p>Was $3000,&nbsp;now <b>$2518</b></p>",
            published="2026-12-06T17:03:14-05:00",
        )
    )

    [post] = parse_feed(DealSite.RFD, body)

    assert post.site is DealSite.RFD
    assert post.post_id == "2835714"
    assert post.url == "https://forums.redflagdeals.com/viewtopic.php?t=2835714"
    assert post.title == 'LG 65" G6 - $2518.19'
    assert post.summary == "Was $3000, now $2518"
    assert post.published_at == datetime(
        2026, 12, 6, 17, 3, 14, tzinfo=timezone(-timedelta(hours=5))
    )
    assert post.tags == frozenset({"hot deals"})


def test_a_yvr_deals_post_keeps_its_tags_lowercased_and_is_listed_once() -> None:
    entry = yvr_entry(
        "vancouver-to-tokyo-japan-954-roundtrip",
        "Vancouver to Tokyo, Japan - $679 to $954 CAD roundtrip [Nonstop Flights]",
        ["Vancouver", "yvr", "japan", "NRT"],
    )

    [post] = parse_feed(DealSite.YVR_DEALS, atom(entry, entry))

    assert post.post_id == "tag:yvrdeals.com,2026:vancouver-to-tokyo-japan-954-roundtrip"
    assert post.url == "https://www.yvrdeals.com/vancouver-to-tokyo-japan-954-roundtrip"
    assert post.tags == frozenset({"vancouver", "yvr", "japan", "nrt"})


@pytest.mark.parametrize(
    "bad_entry",
    [
        rfd_entry(1, "Deal", published="yesterday"),
        rfd_entry(1, "Deal", published="2026-12-06T17:03:14"),
        rfd_entry(1, ""),
        "<entry><title>No link</title><published>2026-12-06T17:03:14Z</published></entry>",
        (
            '<entry><title>Bad link</title><link href="javascript:alert(1)"/>'
            "<published>2026-12-06T17:03:14Z</published></entry>"
        ),
    ],
    ids=["unreadable-date", "date-without-timezone", "blank-title", "no-link", "non-http-link"],
)
def test_a_malformed_entry_is_skipped_without_losing_the_rest(bad_entry: str) -> None:
    posts = parse_feed(DealSite.RFD, atom(bad_entry, rfd_entry(2, "Good deal")))

    assert [post.post_id for post in posts] == ["2"]


def test_an_rfd_link_without_a_post_id_is_skipped() -> None:
    entry = (
        '<entry><title>Odd</title><link href="https://forums.redflagdeals.com/"/>'
        "<published>2026-12-06T17:03:14Z</published></entry>"
    )

    posts = parse_feed(DealSite.RFD, atom(entry, rfd_entry(2, "Good deal")))

    assert [post.post_id for post in posts] == ["2"]


def test_a_feed_whose_every_entry_is_malformed_raises() -> None:
    """Likely a change of format: counted as a failure, not as an empty feed."""
    with pytest.raises(FeedParseError, match="none of its 2 entries"):
        parse_feed(DealSite.RFD, atom(rfd_entry(1, ""), rfd_entry(2, "")))


def test_an_empty_feed_is_no_failure() -> None:
    assert parse_feed(DealSite.RFD, atom()) == []


def test_a_skipped_entry_is_logged_with_what_identifies_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    parse_feed(DealSite.RFD, atom(rfd_entry(1, ""), rfd_entry(2, "Good deal")))

    assert "viewtopic.php?t=1" in caplog.text


@pytest.mark.parametrize(
    "body",
    [b"<html><body>Blocked</body></html>", b"not xml at all"],
    ids=["html-page", "not-xml"],
)
def test_a_body_that_isnt_an_atom_feed_raises(body: bytes) -> None:
    with pytest.raises(FeedParseError):
        parse_feed(DealSite.RFD, body)


@pytest.mark.parametrize("site", list(DealSite))
def test_every_site_can_be_parsed(site: DealSite) -> None:
    posts = parse_feed(site, atom(rfd_entry(3, "Deal")))

    assert len(posts) == 1
