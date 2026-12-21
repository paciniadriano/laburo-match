"""What the user's own writing does that the letter's form rules forbid: their habits.

The form rules (no banned phrases, no semicolons, no colon inside a sentence) are defaults for
text the model writes on its own. When the user writes that way themselves, it is their voice,
so a letter in their name may too: the habits found here are listed in STYLE, where the
guidelines put the user's style above form, and the checks stop counting them as failures.

Only text the user typed counts, never the model's: the paragraphs they wrote about themselves
(THEIR WRITING) and what they added by hand to the letters they sent (in the letter they pasted
back and not in the system's). A letter corrected only through feedback was written by the
model, and a phrase the editor failed to remove would otherwise come back as "theirs" and be
allowed in every later letter. What they asked to avoid wins over their habits.

Pure functions: the caller passes the texts, so the rule is testable without a database.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from src.config.data.banned_phrases import BANNED_PHRASES
from src.core.text import fold

# A colon followed by text on the same line, after at least two words of that line: a colon
# inside a sentence ("Trabajé con: React, Node…"). Not a greeting's ("Estimados:"), a label's
# ("Asunto: …", "Links: …"), a link's ("https://") or a time's ("10:30").
_INNER_COLON = re.compile(r":(?!//)[ \t]+\S")
_LABEL_WORDS = 2


@dataclass(frozen=True)
class Habits:
    phrases: tuple[str, ...] = ()  # banned phrases the user writes themselves
    semicolons: bool = False
    colons: bool = False  # inside a sentence

    def described(self) -> list[str]:
        """The habits as STYLE names them, in English like every instruction."""
        return [
            *(f'the phrase "{phrase}"' for phrase in self.phrases),
            *(["semicolons"] if self.semicolons else []),
            *(["a colon inside a sentence"] if self.colons else []),
        ]


def habits_of(
    own: Sequence[str],
    hand_written: Sequence[tuple[str, str]],
    avoided: Sequence[str],
) -> Habits:
    """`own`: paragraphs the user wrote, theirs whole. `hand_written`: (the system's letter,
    the letter they sent) for each letter they changed by hand: only what they added counts.
    `avoided`: the phrases their style asks to avoid, which are never a habit."""

    def theirs(count: Callable[[str], int]) -> bool:
        return any(count(text) > 0 for text in own) or any(
            count(sent) > count(system) for system, sent in hand_written
        )

    refused = {fold(phrase) for phrase in avoided}
    phrases = tuple(
        phrase
        for phrase in BANNED_PHRASES
        if fold(phrase) not in refused and theirs(_phrase_counter(phrase))
    )
    return Habits(
        phrases=phrases,
        semicolons=theirs(lambda text: text.count(";")),
        colons=theirs(_inner_colons),
    )


def _phrase_counter(phrase: str) -> Callable[[str], int]:
    """How many times a text says the phrase, as whole words, ignoring case, accents and
    hyphens: the way the checks find a banned phrase."""
    term = f" {fold(phrase)} "
    return lambda text: f" {fold(text)} ".count(term)


def _inner_colons(text: str) -> int:
    count = 0
    for line in text.splitlines():
        for match in _INNER_COLON.finditer(line):
            if len(line[: match.start()].split()) >= _LABEL_WORDS:
                count += 1
    return count
