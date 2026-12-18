"""Whether the CV itself writes a language level, next to that language.

A level the person wrote ("English: C1", "Spanish: Native") is their own word, so it is never
asked to confirm and never advised to write; a level the model read from words ("Advanced",
"Fluent") or a certificate's level is the system's reading, which the user confirms.
"""

import re

from src.config.data.levels import NATIVE_LEVEL_WORDS
from src.core.text import has_word

# What separates languages listed on one line: "Inglés C1, Español nativo", "English - C1 /
# Spanish - Native", "Inglés: C1. Español: nativo". A dash is not one: it joins a language to
# its level ("Spanish - Native").
_LIST_SEPARATOR = re.compile(r"[,;|/•·\n]|\.\s")


def cv_writes_level(quote: str, name: str, cefr: str | None) -> bool:
    """`quote` is the CV's line for the language and `name` the language as the CV writes it.

    The level counts only in the part of the line that names the language, so "Español
    nativo" never writes a level for English; a line with one part ("Nativo" under a
    "Spanish" heading) is that language's. Native words count only for C2.
    """
    if not cefr:
        return False
    parts = [part for part in _LIST_SEPARATOR.split(quote) if part.strip()]
    own = [part for part in parts if has_word(part, (name,))] or (parts if len(parts) == 1 else [])
    return any(
        has_word(part, (cefr,)) or (cefr == "C2" and has_word(part, NATIVE_LEVEL_WORDS))
        for part in own
    )
