from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from discordstuff.jobs.letterboxd.models import FeedEntry, FollowedMember, SeenEntry

# How late an entry may show up in the feed after its pubDate and still count as
# new. Entries appear within seconds (verified 2026-11-29); this also absorbs
# clock skew and any caching on Letterboxd's side.
FEED_LAG_ALLOWANCE = timedelta(hours=6)
# More than this from one member in one fetch is a bulk log or diary import, not
# a day's viewing: only the newest are posted and the rest recorded silently.
MAX_ACTIVITY_PER_MEMBER = 10


@dataclass(frozen=True)
class Classification:
    """How one member's fetched feed compares with what's already been seen.

    `activity` entries are posted, and recorded only once that succeeds, so a
    failed send retries next cycle. `record_silently` entries are stored at once
    and never posted; `held_back` counts the new ones among them that were over
    the per-member cap."""

    activity: tuple[FeedEntry, ...]
    record_silently: tuple[SeenEntry, ...]
    held_back: int = 0


def new_entry_cutoff(member: FollowedMember) -> datetime:
    """An unseen entry published before this was already in the feed's window
    and has only slid back into view (a deletion pushed it back into the latest
    50), so it isn't new. Never earlier than `seeded_at`, so nothing from before
    the follow posts."""
    return max(member.seeded_at, member.checked_at - FEED_LAG_ALLOWANCE)


def classify(
    entries: Sequence[FeedEntry], seen: dict[int, bool], cutoff: datetime
) -> Classification:
    """Applies the dedupe table (spec section 2). "New" means first sight of the
    ID, never the watched date, so a backdated Diary entry still notifies."""
    activity: list[FeedEntry] = []
    record_silently: list[SeenEntry] = []
    for entry in entries:
        if entry.entry_id not in seen:
            if entry.published_at < cutoff:
                record_silently.append(entry.as_seen())
            else:
                activity.append(entry)
        elif entry.reviewed and not seen[entry.entry_id]:
            activity.append(entry)
        elif not entry.reviewed and seen[entry.entry_id]:
            # A removed review is tracked, so adding one back counts again.
            record_silently.append(SeenEntry(entry.entry_id, reviewed=False))
        # Anything else changed (rating, review text, likes) is not Activity.
    return _cap(activity, record_silently)


def _cap(activity: list[FeedEntry], record_silently: list[SeenEntry]) -> Classification:
    if len(activity) <= MAX_ACTIVITY_PER_MEMBER:
        return Classification(tuple(activity), tuple(record_silently))
    newest_first = sorted(activity, key=lambda entry: entry.published_at, reverse=True)
    kept, held_back = newest_first[:MAX_ACTIVITY_PER_MEMBER], newest_first[MAX_ACTIVITY_PER_MEMBER:]
    return Classification(
        activity=tuple(kept),
        record_silently=(*record_silently, *(entry.as_seen() for entry in held_back)),
        held_back=len(held_back),
    )
