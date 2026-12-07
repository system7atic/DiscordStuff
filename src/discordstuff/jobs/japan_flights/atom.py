"""Reading Atom feeds: the one module that touches ElementTree, shared by the
feed parser and each Deal site's own rules.

bandit flags ElementTree for untrusted XML (B405, B314). Here it's safe: the
bundled Expat (2.4.0 and later) caps entity expansion, so a "billion laughs"
body fails to parse instead of exhausting memory, and ElementTree never fetches
external entities or DTDs. Both are marked `nosec` below for that reason."""

from typing import NamedTuple
from urllib.parse import urlparse
from xml.etree.ElementTree import Element, ParseError, fromstring  # nosec B405

ATOM = "{http://www.w3.org/2005/Atom}"

__all__ = [
    "ATOM",
    "BadEntryError",
    "Element",
    "ParseError",
    "PostIdentity",
    "entry_link",
    "entry_text",
    "parse_document",
]


class BadEntryError(Exception):
    """One entry is missing something a Deal post needs."""


class PostIdentity(NamedTuple):
    """What identifies a Deal post: its ID, stable per site, and the link to
    show for it."""

    post_id: str
    url: str


def parse_document(body: bytes) -> Element:
    """Raises ParseError when the body isn't well-formed XML."""
    # Safe from entity attacks: see the module docstring.
    return fromstring(body)  # nosec B314


def entry_text(entry: Element, name: str) -> str:
    value = (entry.findtext(f"{ATOM}{name}") or "").strip()
    if not value:
        raise BadEntryError(f"no <{name}>")
    return value


def entry_link(entry: Element) -> str:
    element = entry.find(f"{ATOM}link")
    href = (element.get("href") or "").strip() if element is not None else ""
    if urlparse(href).scheme not in ("http", "https"):
        raise BadEntryError(f"no http(s) link, got {href!r}")
    return href
