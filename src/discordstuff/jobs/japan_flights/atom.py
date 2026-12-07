"""Reading single fields from an Atom feed entry, shared by the feed parser and
each Deal site's own rules."""

import xml.etree.ElementTree as ET
from urllib.parse import urlparse

ATOM = "{http://www.w3.org/2005/Atom}"


class BadEntryError(Exception):
    """One entry is missing something a Deal post needs."""


def entry_text(entry: ET.Element, name: str) -> str:
    value = (entry.findtext(f"{ATOM}{name}") or "").strip()
    if not value:
        raise BadEntryError(f"no <{name}>")
    return value


def entry_link(entry: ET.Element) -> str:
    element = entry.find(f"{ATOM}link")
    href = (element.get("href") or "").strip() if element is not None else ""
    if urlparse(href).scheme not in ("http", "https"):
        raise BadEntryError(f"no http(s) link, got {href!r}")
    return href
