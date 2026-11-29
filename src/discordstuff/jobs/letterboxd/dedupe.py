from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from discordstuff.jobs.letterboxd.models import FeedEntry, SeenEntry


@dataclass(frozen=True)
class Classification:
    """How one member's fetched feed compares with what's already been seen.

    `activity` entries are posted, and recorded only once that succeeds, so a
    failed send retries next cycle. `record_silently` entries are stored at once
    and never posted."""

    activity: tuple[FeedEntry, ...]
    record_silently: tuple[SeenEntry, ...]


def classify(
    entries: Sequence[FeedEntry], seen: dict[int, bool], seeded_at: datetime
) -> Classification:
    """Applies the dedupe table (spec section 2). "New" means first sight of the
    ID, never the watched date, so a backdated Diary entry still notifies."""
    activity: list[FeedEntry] = []
    record_silently: list[SeenEntry] = []
    for entry in entries:
        if entry.entry_id not in seen:
            # An unseen entry from before following is one a deletion slid back
            # into the 50-entry window, not something new.
            if entry.published_at < seeded_at:
                record_silently.append(SeenEntry(entry.entry_id, entry.reviewed))
            else:
                activity.append(entry)
        elif entry.reviewed and not seen[entry.entry_id]:
            activity.append(entry)
        elif not entry.reviewed and seen[entry.entry_id]:
            # A removed review is tracked, so adding one back counts again.
            record_silently.append(SeenEntry(entry.entry_id, reviewed=False))
        # Anything else changed (rating, review text, likes) is not Activity.
    return Classification(activity=tuple(activity), record_silently=tuple(record_silently))
