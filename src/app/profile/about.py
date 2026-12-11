"""The user's "about me": a few lines about themselves, kept in their own words.

A letter cites it like any evidence item, so the truthfulness checks read its words, and the
writer takes from it who the candidate is and what interests them; matching never reads it (an
interest proves no requirement). It is the user's own statement, so its years stand as they
wrote them ("almost 20 years" for 18.4): the preview says so once, and never blocks it.

The parser copies the text, and code checks that it did: every word must come from what the
user said or from their current text, so a model that summarized or "improved" it is caught.
Pure functions, testable without a database or a model.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from src.core.text import fold, stated_years
from src.db.models import Evidence
from src.models.profile_update import ProfileDiff

ABOUT_NAME = "About me"
ABOUT_MAX_CHARS = 1000


@dataclass(frozen=True)
class AboutCheck:
    diff: ProfileDiff  # without the about text when it cannot be kept
    not_applied: list[str]


def current_about(evidence: Sequence[Evidence]) -> str:
    return next((row.quote for row in evidence if row.kind == "about" and row.active), "")


def check_about(diff: ProfileDiff, request: str, current: str) -> AboutCheck:
    """Keep the new text only if it is the user's: their words, within the length kept."""
    text = (diff.about or "").strip()
    if diff.about is None:
        return AboutCheck(diff, [])
    if len(text) > ABOUT_MAX_CHARS:
        reason = f"About me: at most {ABOUT_MAX_CHARS} characters; ask them for a shorter one."
    elif not set(_words(text)) <= set(_words(request)) | set(_words(current)):
        reason = "About me: it must be their own words; pass their text exactly as they wrote it."
    else:
        return AboutCheck(diff.model_copy(update={"about": text}), [])
    return AboutCheck(diff.model_copy(update={"about": None}), [reason])


def about_years_note(text: str, total_years: float | None) -> str:
    """One neutral line when the text states more years than the CV's dates add up to."""
    above = [years for years in stated_years(text) if total_years is None or years > total_years]
    if not above:
        return ""
    shown = "no dated jobs" if total_years is None else f"{total_years:g} years"
    return (
        f'Your "about me" says {above[0]:g} years; the dates in your CV add up to {shown}. '
        "It stays as you wrote it."
    )


def _words(text: str) -> list[str]:
    return fold(text).split()
