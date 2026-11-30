"""Check that a quote the model gave really appears in the CV text.

PDF text is not the text the person typed: lines break inside words ("conocimien-\\nto"),
headings come out in capitals, ligatures may be a single character ("ﬁ") or an unmapped glyph
("arti(cid:28)cial"). A quote counts as verbatim when it matches ignoring whitespace,
hyphens, case and Unicode compatibility forms, with each unmapped glyph standing for one to
three characters (an accented letter or a dash is one, a ligature two or three). Nothing else is
forgiven: a paraphrase or a quote stitched from two places still fails.
"""

import re
import unicodedata
from functools import cache

UNMAPPED_GLYPH = re.compile(r"\(cid:\d+\)")
WILDCARD = "\x00"  # what an unmapped glyph becomes in the comparison form
MAX_GLYPH_CHARS = 3  # "ffi" is the longest ligature
_IGNORED = re.compile(r"[\s\-­‐‑]")  # whitespace, hyphens, soft hyphen


def comparison_form(text: str) -> str:
    text = UNMAPPED_GLYPH.sub(WILDCARD, text)
    return _IGNORED.sub("", unicodedata.normalize("NFKC", text).casefold())


def contains_verbatim(quote: str, cv_text: str) -> bool:
    needle = comparison_form(quote)
    if not needle:
        return False
    haystack = comparison_form(cv_text)
    if needle in haystack:
        return True
    if WILDCARD not in haystack:
        return False
    return any(_matches_at(haystack, start, needle) for start in range(len(haystack)))


def _matches_at(haystack: str, start: int, needle: str) -> bool:
    """Whether `needle` matches the text from `start`, with wildcards in the text."""

    @cache
    def match(h: int, n: int) -> bool:
        if n == len(needle):
            return True
        if h == len(haystack):
            return False
        char = haystack[h]
        if char == WILDCARD and needle[n] != WILDCARD:
            return any(
                match(h + 1, n + k) for k in range(1, MAX_GLYPH_CHARS + 1) if n + k <= len(needle)
            )
        return char == needle[n] and match(h + 1, n + 1)

    return match(start, 0)
