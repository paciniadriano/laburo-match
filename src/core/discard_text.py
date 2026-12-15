"""Why a job was left out, in words a person can act on, with the concrete value behind it.

"Mentions a word you excluded" leaves the user guessing which word; "Mentions 'crypto', a word
you excluded" tells them what to change if they want the job back. The value is stored with the
discard (`run_jobs.prefilter_detail`); a row judged before it existed has none and keeps the
general words. Cards and `explain_match` both say it, so it lives in `core/`.
"""

from collections.abc import Callable

from src.config.constants import AVOIDED_STACK, PREFILTER_REASON_TEXT

_MODALITY_WORDS = {"hybrid": "Hybrid", "onsite": "On-site"}


def discard_text(reason: str, detail: str) -> str:
    """The sentence for a discard; the general one when there is no detail to say."""
    with_detail = _WITH_DETAIL.get(reason)
    if detail and with_detail is not None:
        return with_detail(detail)
    return PREFILTER_REASON_TEXT.get(reason, reason)


_WITH_DETAIL: dict[str, Callable[[str], str]] = {
    "too_old": lambda days: (
        f"Published more than {days} days ago; many postings that old are already closed."
    ),
    "office_abroad": lambda place: f"Hybrid or on-site, and every office is abroad: {place}.",
    "residence_abroad": lambda place: f"Remote, but only for people who live in {place}.",
    "modality": lambda modality: (
        f"{_MODALITY_WORDS.get(modality, modality)}, a way of working your profile does not accept."
    ),
    "excluded_company": lambda company: f"From {company}, an employer you excluded.",
    "excluded_keyword": lambda word: f"Mentions '{word}', a word you excluded.",
    "below_seniority": lambda level: (
        f"Its title asks for a {level} level, below the lowest you want."
    ),
    AVOIDED_STACK: lambda names: f"Requires {names}, which you said you do not want to work with.",
}
