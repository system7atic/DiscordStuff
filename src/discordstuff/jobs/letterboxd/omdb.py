"""OMDb (www.omdbapi.com), which second opinions and /film both ask. It needs
a free API key, sent in the query string, so neither a request URL nor an
exception's text (which can include it) is ever logged."""

from typing import Any

OMDB_URL = "https://www.omdbapi.com/"
# OMDb answers HTTP 200 with {"Response": "False", "Error": ...} when it has
# nothing to give; these two are the expected ones (checked 2026-12-05).
NOT_FOUND_ERROR = "Movie not found!"
TOO_MANY_RESULTS_ERROR = "Too many results."


def is_answer(data: Any) -> bool:
    """Whether decoded OMDb JSON is a real answer rather than an error."""
    return isinstance(data, dict) and data.get("Response") == "True"


def error_of(data: Any) -> str:
    """The error OMDb gave instead of an answer."""
    return str(data.get("Error", "")) if isinstance(data, dict) else "not a JSON object"
