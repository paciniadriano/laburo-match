"""Check the LLM's output against the posting text. Code, not the model, decides what is real.

Quotes must appear verbatim in the posting (whitespace aside) and `apply_email` must be a valid
address that appears in it. A restriction that loses its quotes can no longer justify a hard
verdict, so it is downgraded to `inferred`, which can only make a job `doubtful`. A place it
excludes counts only when its verified quotes name it.

A requirement whose quote is not in the text keeps its place (it can only lower the fit, never
discard the job) but loses the quote, so nothing invented is ever shown as the posting's words.
A flag is only a badge resting on its quote: without one it is dropped.
"""

import re
from dataclasses import dataclass

from src.core.text import fold
from src.models.job_facts import JobFacts, Requirement, Restriction

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# A contradiction needs two statements; any other kind needs at least one.
_MIN_QUOTES = {"explicit": 1, "contradictory": 2}


@dataclass(frozen=True)
class Verified:
    facts: JobFacts
    quotes_dropped: int  # quotes not found in the text (the model made them up or altered them)
    restrictions_downgraded: int
    email_rejected: bool
    excluded_places_dropped: int = 0  # not named by any verified quote of their restriction
    requirement_quotes_dropped: int = 0
    flags_dropped: int = 0


def _squash(text: str) -> str:
    """Collapse whitespace so a quote that spans a line break still matches."""
    return " ".join(text.split())


def _in_text(quote: str, haystack: str) -> bool:
    return bool(_squash(quote)) and _squash(quote) in haystack


def quote_in(quote: str, text: str) -> bool:
    """The quote appears verbatim in the text, whitespace aside."""
    return _in_text(quote, _squash(text))


def _named_in(place: str, quotes: list[str]) -> bool:
    """Whole words, accents and case aside: "Brasil" is named by "No se aceptan de Brasil"."""
    folded = fold(place)
    return bool(folded) and f" {folded} " in f" {fold(' '.join(quotes))} "


def verify_facts(facts: JobFacts, posting_text: str) -> Verified:
    haystack = _squash(posting_text)
    quotes_dropped = 0
    downgraded = 0
    places_dropped = 0
    restrictions: list[Restriction] = []

    for restriction in facts.restrictions:
        kept = [q for q in restriction.quotes if _in_text(q, haystack)]
        quotes_dropped += len(restriction.quotes) - len(kept)
        evidence_kind = restriction.evidence_kind
        if len(kept) < _MIN_QUOTES.get(evidence_kind, 0):
            evidence_kind = "inferred"
            downgraded += 1
        excluded = [place for place in restriction.excluded_places if _named_in(place, kept)]
        places_dropped += len(restriction.excluded_places) - len(excluded)
        restrictions.append(
            restriction.model_copy(
                update={"quotes": kept, "evidence_kind": evidence_kind, "excluded_places": excluded}
            )
        )

    requirements: list[Requirement] = []
    requirement_quotes_dropped = 0
    for requirement in facts.requirements:
        if requirement.quote and not _in_text(requirement.quote, haystack):
            requirement = requirement.model_copy(update={"quote": ""})
            requirement_quotes_dropped += 1
        requirements.append(requirement)

    flags = [flag for flag in facts.flags if _in_text(flag.quote, haystack)]

    email = facts.apply_email
    email_rejected = bool(email) and not (_EMAIL.match(email) and email in posting_text)
    if email_rejected:
        email = ""

    verified = facts.model_copy(
        update={
            "restrictions": restrictions,
            "apply_email": email,
            "requirements": requirements,
            "flags": flags,
        }
    )
    return Verified(
        verified,
        quotes_dropped,
        downgraded,
        email_rejected,
        excluded_places_dropped=places_dropped,
        requirement_quotes_dropped=requirement_quotes_dropped,
        flags_dropped=len(facts.flags) - len(flags),
    )
