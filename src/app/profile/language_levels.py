"""Whether the CV itself writes a language level, in the line it gives for that language.

A level the person wrote ("English: C1", "Spanish: Native") is their own word, so it is never
asked to confirm and never advised to write; a level the model read from words ("Advanced",
"Fluent") or a certificate's level is the system's reading, which the user confirms.
"""

from src.config.data.levels import NATIVE_LEVEL_WORDS
from src.core.text import has_word


def cv_writes_level(quote: str, cefr: str | None) -> bool:
    """`quote` is the CV's line for the language; native words count only for C2."""
    if not cefr:
        return False
    return has_word(quote, (cefr,)) or (cefr == "C2" and has_word(quote, NATIVE_LEVEL_WORDS))
