"""Seniority levels: their order, and the words a job title names them with.

The order serves the seniority badge and the user's seniority floor. The words are read only
in titles: a title is the employer's label for the opening, while the text also talks about
others ("you will mentor juniors", "strong juniors are welcome too"), and the extraction's
reading of the level was wrong in 3 of the 8 jobs it called junior only (2026-12-10).
"""

import re

from src.core.text import fold
from src.models.profile import Seniority

# Staff and lead are one step: "lead" names a role more than a level above staff, so a staff
# engineer is not "under" a lead position.
RANK: dict[Seniority, int] = {
    "intern": 0,
    "junior": 1,
    "mid": 2,
    "senior": 3,
    "staff": 4,
    "lead": 4,
}

# Folded words (lowercase, no accents, punctuation as spaces: "Jr." -> "jr", "Júnior" ->
# "junior", "Mid-Level" -> "mid level"), in English, Spanish and Portuguese. Mid comes first:
# "semi senior" holds "senior", so its words are taken out of the title before the others are
# looked for. "Associate" is left out: it means junior at some employers and a plain employee
# at others.
_TITLE_WORDS: tuple[tuple[Seniority, tuple[str, ...]], ...] = (
    ("mid", ("semi senior", "semisenior", "semi sr", "ssr", "mid level", "mid", "pleno")),
    ("intern", ("intern", "internship", "trainee", "pasante", "pasantia", "practicante")),
    ("intern", ("estagiario", "estagio")),
    ("junior", ("junior", "jr", "entry level")),
    ("senior", ("senior", "sr")),
    ("staff", ("staff", "principal")),
    ("lead", ("lead", "leader", "lider", "head")),
)
_PATTERNS: tuple[tuple[Seniority, re.Pattern[str]], ...] = tuple(
    (level, re.compile(r"\b(?:" + "|".join(re.escape(word) for word in words) + r")\b"))
    for level, words in _TITLE_WORDS
)


def title_levels(title: str) -> set[Seniority]:
    """The levels a title names: "Jr/SSr Fullstack Developer" -> {junior, mid}."""
    text = fold(title)
    found: set[Seniority] = set()
    for level, pattern in _PATTERNS:
        if pattern.search(text):
            found.add(level)
            text = pattern.sub(" ", text)
    return found
