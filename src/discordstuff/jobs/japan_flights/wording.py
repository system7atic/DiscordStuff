"""Wording that marks a Deal post as a round-trip flight from Vancouver to
Japan: the patterns each Deal site's rules are built from."""

import re
from collections.abc import Iterable

_VANCOUVER_NAMES = r"vancouver|yvr"
# Sales from all of B.C. or the West include Vancouver.
_ORIGIN_NAMES = rf"{_VANCOUVER_NAMES}|western canada|british columbia|b\.c\.|bc"
_JAPAN_PLACE_NAMES = (
    r"japan|tokyo|osaka|kyoto|sapporo|hokkaido|fukuoka|okinawa|naha|nagoya|narita|"
    r"haneda|kansai|sendai|hiroshima|kobe|kagoshima|kumamoto|nagasaki|matsuyama|okayama|"
    r"niigata|yokohama|ishigaki"
)
_JAPAN_CODES = r"NRT|HND|KIX|ITM|CTS|FUK|OKA|NGO|SDJ|HIJ|UKB|KOJ|KMJ|NGS|MYJ|OKJ|KIJ"
# Canadian departure points that aren't Vancouver, B.C.'s other airports
# included: a deal from only these isn't from YVR.
_OTHER_ORIGINS = (
    r"toronto|calgary|edmonton|montreal|ottawa|winnipeg|halifax|quebec|regina|saskatoon|"
    r"victoria|kelowna|abbotsford|nanaimo|comox|kamloops|prince george|"
    r"yyz|yyc|yeg|yul|yow|ywg|yhz|yqb|yqr|yxe|yyj|ylw|yxx|ycd|yqq|yka|yxs"
)
# What joins the two ends of a route: "Vancouver to Tokyo", "YVR-NRT", "YVR → KIX".
_ROUTE_JOIN = r"(?:-|–|>|→|to\b)"

VANCOUVER = re.compile(rf"(?<!\w)({_VANCOUVER_NAMES})(?!\w)", re.IGNORECASE)
# Vancouver, or a sale from all of B.C. or the West.
ORIGIN = re.compile(rf"(?<!\w)({_ORIGIN_NAMES})(?!\w)", re.IGNORECASE)
FROM_ORIGIN = re.compile(rf"\bfrom\s+({_ORIGIN_NAMES})(?!\w)", re.IGNORECASE)
OTHER_ORIGIN = re.compile(rf"\b({_OTHER_ORIGINS})\b", re.IGNORECASE)
# A post's text saying the flights leave Vancouver: "from Vancouver", "YVR to",
# "Vancouver (YVR) -".
DEPARTS_VANCOUVER = re.compile(
    rf"\bfrom\s+({_VANCOUVER_NAMES})\b|\b({_VANCOUVER_NAMES})\b\s*(\(yvr\)\s*)?{_ROUTE_JOIN}",
    re.IGNORECASE,
)
# Words just before a mention that take it back: "not from Vancouver", "Not Japan".
NEGATION = re.compile(r"\b(not|no|isn't|except|excluding)\b[^.\n]{0,15}$", re.IGNORECASE)
# ...or just after it: "Vancouver to Tokyo is excluded". Kept short, so a later
# "(taxes not included)" can't take back the route before it.
NEGATED_AFTER = re.compile(
    r"^[^.\n]{0,12}?\b(excluded|not available|unavailable|doesn't apply|does not apply)\b",
    re.IGNORECASE,
)

JAPAN_PLACES = re.compile(rf"\b({_JAPAN_PLACE_NAMES})\b", re.IGNORECASE)
# Airport codes only in capitals, since "oka" or "fuk" are parts of words...
JAPAN_AIRPORT_CODES = re.compile(rf"\b({_JAPAN_CODES})\b")
# ...or in any case when written as a route from YVR, like "yvr-nrt".
YVR_TO_JAPAN_ROUTE = re.compile(rf"\byvr\s*(?:/|{_ROUTE_JOIN})\s*({_JAPAN_CODES})\b", re.IGNORECASE)
# A title written as a route from Vancouver to Japan: "Vancouver to Tokyo",
# "YVR (YVR) - KIX".
VANCOUVER_TO_JAPAN = re.compile(
    rf"\b({_VANCOUVER_NAMES})\b\s*(\(\w{{3}}\)\s*)?{_ROUTE_JOIN}\s*"
    rf"({_JAPAN_PLACE_NAMES}|{_JAPAN_CODES})\b",
    re.IGNORECASE,
)
# ...or the other way: "Tokyo to Vancouver", "Tokyo (NRT) - YVR", "NRT-YVR".
JAPAN_TO_VANCOUVER = re.compile(
    rf"\b({_JAPAN_PLACE_NAMES}|{_JAPAN_CODES})\b\s*(\(\w{{3}}\)\s*)?{_ROUTE_JOIN}\s*"
    rf"({_VANCOUVER_NAMES})\b",
    re.IGNORECASE,
)
# Airlines named after Japan, which say nothing about where a flight goes
# ("Japan Airlines Vancouver to Seoul").
JAPANESE_AIRLINE_NAMES = re.compile(r"\b(japan air ?lines|all nippon airways)\b", re.IGNORECASE)
ASIA = re.compile(r"\b(asia|asian|asia[- ]pacific|trans-?pacific)\b", re.IGNORECASE)

# Something in a title that says it's about flying.
FLYING = re.compile(
    r"\b(flights?|airfares?|fares?|return|roundtrip|round[- ]trip|one[- ]way|"
    r"non-?stop|direct|economy|business class|first class|airlines?|airways|air canada|"
    r"westjet|zip ?air|flair|jal|ana|all nippon|cathay|korean air|eva air|united|delta|"
    r"philippine airlines|air transat|aeroplan)\b",
    re.IGNORECASE,
)
# "Fly" alone is too loose ("Canucks tickets, fly to Japan?"), so it only counts
# beside a price ("Fly Vancouver to Tokyo from $699").
_WEAK_FLYING = re.compile(r"\b(fly|flying)\b", re.IGNORECASE)
_PRICE = re.compile(r"\$\s?\d")
# Things to buy for Japan that aren't flights. A title naming one is only about
# flying if it also says flight or airfare ("flight + hotel"), not just "fly
# from Vancouver".
_NOT_A_FLIGHT = re.compile(
    r"\b(hotels?|resorts?|ryokan|e-?sims?|sim cards?|jr pass|rail pass(es)?|cruises?|tours?|"
    r"ramen)\b",
    re.IGNORECASE,
)
_SAYS_FLIGHT = re.compile(r"\b(flights?|airfares?)\b", re.IGNORECASE)
_ONE_WAY = re.compile(r"\bone[- ]way\b", re.IGNORECASE)
_ROUND_TRIP = re.compile(r"\b(return|roundtrip|round[- ]trip|r/t)\b", re.IGNORECASE)


def names_japan(text: str) -> bool:
    return bool(JAPAN_PLACES.search(text) or names_japan_code(text))


def names_japan_code(text: str) -> bool:
    return bool(JAPAN_AIRPORT_CODES.search(text) or YVR_TO_JAPAN_ROUTE.search(text))


def says_japan(text: str) -> bool:
    """Japan named in a post's text, and not taken back ("Seoul, Taipei. Not
    Japan.")."""
    return _any_not_negated(
        text,
        [
            *JAPAN_PLACES.finditer(text),
            *JAPAN_AIRPORT_CODES.finditer(text),
            *YVR_TO_JAPAN_ROUTE.finditer(text),
        ],
    )


def is_about_flying(title: str) -> bool:
    if _NOT_A_FLIGHT.search(title) and not _SAYS_FLIGHT.search(title):
        return False
    if FLYING.search(title) or names_japan_code(title):
        return True
    return bool(_WEAK_FLYING.search(title) and _PRICE.search(title))


def is_one_way_only(text: str) -> bool:
    """Says one way somewhere, without giving a round-trip price anywhere."""
    return bool(_ONE_WAY.search(text)) and not _ROUND_TRIP.search(text)


def says_departs_vancouver(text: str) -> bool:
    """A departure from Vancouver that isn't taken back ("not from Vancouver",
    "Vancouver to Tokyo is excluded")."""
    return _any_not_negated(text, DEPARTS_VANCOUVER.finditer(text))


def _any_not_negated(text: str, matches: Iterable[re.Match[str]]) -> bool:
    return any(
        not NEGATION.search(text[: match.start()]) and not NEGATED_AFTER.search(text[match.end() :])
        for match in matches
    )
