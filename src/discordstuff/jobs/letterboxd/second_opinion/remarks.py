"""The remarks on a second-opinion card. Kept good-natured: they tease the
five-star habit, never the person. Plain text only (no markdown characters),
since the card renders each one in italics."""

import random
from collections.abc import Sequence

# Any five-star rating, when everyone else's verdict is unknown or middling.
GENERAL_REMARKS: tuple[str, ...] = (
    "Five stars. Shocking absolutely no one.",
    "Another five stars. The scale only goes one way here.",
    "Five stars, as is tradition.",
    "Rated five stars, like the previous several hundred.",
    "The five-star button is starting to wear out.",
    "Five stars. Critics are scrambling to keep up.",
    "A five-star rating, freshly minted from the five-star factory.",
    "Somewhere, a half-star sheds a single tear.",
    "Five stars. This account has never met a film it didn't love.",
    "Five out of five. It's less a rating than a greeting.",
    "Breaking: local cinephile enjoys film, rates it five stars. More at eleven.",
    "Five stars. The other four ratings remain unused, still in the packaging.",
    "Five stars. Statistically, this was always going to happen.",
    "The rating is five stars. The rating is always five stars.",
    "Five stars. Letterboxd should just make this the default.",
    "Five stars, delivered with the consistency of a metronome.",
    "Five stars. The bar is on the floor and the film cleared it.",
    "Gave it five stars, which is to say: watched it.",
    "Five stars. A bold, unprecedented choice, if you ignore all precedent.",
    "Five stars. Even the end credits probably earned four of them.",
    "The stars have aligned. All five of them. Again.",
    "Five stars. Grade inflation has reached the cinema.",
    "Five stars, because the six-star option is still in development.",
    "Five stars. Nobody tell the film it's not special.",
    "Five stars. Roger Ebert is spinning, but appreciatively.",
    "Five stars. A rating so reliable you could set your watch by it.",
    "Five stars. The jury was out for under a second.",
    "Rated five stars before the opening logo finished.",
    "Five stars. Every film is someone's favourite film, and it's always this account's.",
    "Five stars, the default setting since the account was made.",
    "Five stars. The ratings distribution chart is just one very tall bar.",
    "Five stars. Hard-hitting criticism as always.",
    "Five stars. Not even a half-star of doubt.",
    "Five stars. The film thanks you, and so does its marketing team.",
    "Five stars. Someone has to keep the averages up.",
    "Five stars. This rating has been independently verified as five stars.",
    "Five stars. A perfect score, much like every other score.",
    "Five stars. Discernment is overrated anyway.",
    "Five stars. Love is blind, and apparently so is the rating.",
    "Five stars. If enthusiasm were a rating scale, this would be it.",
    "Five stars. A masterpiece, as all films are.",
    "Five stars. The studio may want to put this on the poster. Every studio.",
    "Five stars. Consistency is a virtue, technically.",
    "Five stars. There's a hot take hidden in here somewhere. There isn't.",
    "Five stars. The algorithm has learned nothing from this account.",
    "Five stars. At this point it's a signature, not a score.",
    "Five stars. Low standards are still standards.",
    "Five stars. The pure joy of cinema, uncut by critical thought.",
    "Five stars. That's a lot of masterpieces for one year.",
    "Five stars. Imagine being this happy all the time.",
    "Five stars. The film could have been a screensaver and this would still be five stars.",
    "Five stars. A rating sponsored by unconditional love.",
    "Five stars. Someone check whether the other stars are clickable.",
    "Five stars. The Criterion Collection has been notified.",
    "Five stars. We'll never know if it was actually good.",
    "Five stars. Useful information, as ever.",
    "Five stars. Positivity: unbeatable. Signal: zero.",
    "Five stars. This account hasn't had a bad night at the movies in years.",
    "Five stars, a number chosen entirely at not-random.",
    "Five stars. A completely normal amount of stars to give everything.",
    "Five stars. The rating that launched a thousand eye-rolls.",
    "Five stars. It's not a review, it's a lifestyle.",
    "Five stars. The second opinion below may be more informative.",
    "Five stars. For context, so was everything else this month.",
    "Five stars. Everything is cinema if you believe hard enough.",
    "Five stars. It's giving 'participation trophy'.",
    "Five stars. The film didn't even have to try.",
    "Five stars. The bot is legally required to point out that this is not news.",
    "Five stars. Please enjoy this complimentary reality check below.",
    "Five stars. Some people collect stamps; this account collects five-star ratings.",
)

# Five stars when everyone else rated it below about 2.75 out of 5.
LOW_CONSENSUS_REMARKS: tuple[str, ...] = (
    "Five stars. Everyone else would like a word.",
    "Five stars, against the considered opinion of the entire internet.",
    "Five stars. The rest of the world saw a different film.",
    "Five stars. Bold. Wrong, but bold.",
    "Five stars. The critics and the audience agree, just not with this.",
    "Five stars. A brave stand against overwhelming evidence.",
    "Five stars. Someone had to love it, and it's always this account.",
    "Five stars. Contrarian, or just doesn't own the other buttons?",
    "Five stars. The consensus below is not a typo. Neither, sadly, is the five.",
    "Five stars. History may vindicate this. History may not.",
    "Five stars. Even the director would probably settle for three.",
    "Five stars. The rest of Letterboxd is filing a formal complaint.",
    "Five stars. This is how cult classics start, allegedly.",
    "Five stars. Hot take, served lukewarm.",
)

# Five stars when everyone else rated it at least about 4.25 out of 5.
AGREEING_REMARKS: tuple[str, ...] = (
    "Five stars. For once, everyone else agrees.",
    "Five stars. A stopped clock is right twice a day, and this is one of those times.",
    "Five stars, and this time it's actually earned.",
    "Five stars. The broken compass points north today.",
    "Five stars. Enjoy this rare moment of consensus.",
    "Five stars. Even the critics nodded along this time.",
    "Five stars. Right answer, same method as always.",
    "Five stars. Finally, a five-star rating with supporting evidence.",
    "Five stars. The world caught up, briefly.",
    "Five stars, and the second opinion below backs it up for once.",
)

# Anything other than five stars, which is the real news.
NOT_FIVE_REMARKS: tuple[str, ...] = (
    "Less than five stars. Screenshot this, it may never happen again.",
    "Not five stars?! Someone check on them.",
    "Under five stars. The film must have done something truly unforgivable.",
    "A rating below five. Historians will study this day.",
    "Not five stars. Was the account hacked?",
    "Below five stars. This is the harshest review of the year.",
    "Not a five. The five-star button must finally be broken.",
    "Under five stars. Mark the calendar.",
    "A non-five rating, spotted in the wild. Extremely rare.",
    "Not five stars. Whatever this film did, it must have been personal.",
)


class RemarkBag:
    """Draws remarks in a shuffled order, using every one before any repeats,
    and never the same one twice in a row across a reshuffle. Held in memory, so
    a restart starts a fresh shuffle."""

    def __init__(self, remarks: Sequence[str], rng: random.Random):
        if not remarks:
            raise ValueError("a RemarkBag needs at least one remark")
        self._remarks = tuple(remarks)
        self._rng = rng
        self._queue: list[str] = []
        self._last: str | None = None

    def draw(self) -> str:
        if not self._queue:
            self._queue = self._shuffled()
        remark = self._queue.pop()
        self._last = remark
        return remark

    def _shuffled(self) -> list[str]:
        order = list(self._remarks)
        self._rng.shuffle(order)
        # Popped from the end, so the end is next: keep it off the last one.
        if len(order) > 1 and order[-1] == self._last:
            order[0], order[-1] = order[-1], order[0]
        return order
