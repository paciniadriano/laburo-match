"""Seniority levels: their order, and the words a job title names them with.

The order serves the user's seniority floor. The words are read only in titles: a title is the
employer's label for the opening, while the text also talks about others ("you will mentor
juniors", "strong juniors are welcome too"), and the extraction's reading of the level was wrong
in 3 of the 8 jobs it called junior only (2026-12-10). When a title names no level, the level
the job site declares on its form stands in (`stated_levels`).
"""

import re

from src.core.text import fold
from src.models.profile import Seniority

# Staff and lead are one step: "lead" names a role more than a level above staff, so a floor of
# staff keeps lead jobs and the other way round.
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


# How a level is written for the user (server messages are English; the host translates).
LEVEL_WORDS: dict[Seniority, str] = {
    "intern": "intern",
    "junior": "junior",
    "mid": "mid-level",
    "senior": "senior",
    "staff": "staff",
    "lead": "lead",
}


def stated_levels(title: str, declared: Seniority | None) -> set[Seniority]:
    """The levels a job states: the ones its title names, else the one its source declares on
    its form. Never the model's reading of the text: a level only decides something (the
    seniority floor) or is shown (the card) when the employer wrote it."""
    levels = title_levels(title)
    if levels:
        return levels
    return {declared} if declared else set()
