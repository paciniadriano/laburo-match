"""Where the next page of a job list starts: an opaque cursor the previous page returned.

A position (an offset) breaks as soon as the user decides on cards of the page: decided jobs
leave the list and everything after them moves up, so "skip 10" skips jobs never shown. The
cursor instead keeps the sort key of the last card shown, as it was when shown, so the next page
starts right after it whatever the user decided in between (also on that very card). It also
keeps how many cards were shown before, so every host numbers the cards the same way
(11-20 after 1-10) without counting.

It is base64 of a small JSON document: opaque to the host, which only copies it. A cursor
someone edited can only point at another place in the user's own list.
"""

import base64
import binascii
import json
from dataclasses import dataclass
from typing import Any

from src.core.errors import InvalidInputError

BAD_CURSOR = "Pass `after` exactly as the previous page's next_after gave it, or leave it empty."


@dataclass(frozen=True)
class Cursor:
    key: list[Any]  # the sort key of the last card shown, as JSON lists
    shown: int  # how many cards came before the next page


def as_key(key: Any) -> list[Any]:
    """A sort key in the form a cursor stores it, so the two compare: tuples become lists."""
    return json.loads(json.dumps(key))


def encode(key: Any, shown: int) -> str:
    document = json.dumps({"k": as_key(key), "n": shown}, separators=(",", ":"))
    return base64.urlsafe_b64encode(document.encode()).decode().rstrip("=")


def decode(text: str) -> Cursor | None:
    """None for the first page; a cursor that was not one of ours is refused."""
    text = text.strip()
    if not text:
        return None
    try:
        padded = text + "=" * (-len(text) % 4)
        document = json.loads(base64.urlsafe_b64decode(padded.encode()))
        key, shown = document["k"], document["n"]
    except binascii.Error, ValueError, TypeError, KeyError, UnicodeDecodeError:
        raise InvalidInputError(BAD_CURSOR) from None
    if not isinstance(key, list) or not isinstance(shown, int) or shown < 0:
        raise InvalidInputError(BAD_CURSOR)
    return Cursor(key, shown)
