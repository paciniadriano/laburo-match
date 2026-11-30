"""Scores for the profile_build eval: pure functions on one CV's labels and what the system read.

Two points of measurement, on purpose. What the model *proposed* (the raw draft) says how well
the prompt works; what code *kept* (the verified evidence) is what the rest of the system sees,
and the only one that gates the eval: guards live in code, not in the prompt.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from src.app.profile.cv_verify import EvidenceDraft
from src.app.profile.periods import parse_period
from src.app.profile.quotes import contains_verbatim
from src.core.text import fold
from src.models.cv_profile import CvProfileDraft


def _key(name: str) -> str:
    """Names compare without case, accents, punctuation or spaces: "Next.js" is "NextJS"."""
    return fold(name).replace(" ", "")


def _alnum(text: str) -> str:
    """Letters and digits only, so "12.345.678" is found inside "DNI 12345678"."""
    return "".join(ch for ch in text.casefold() if ch.isalnum())


@dataclass(frozen=True)
class ExperienceScore:
    company: str
    found: bool  # an experience naming the company was read
    title_ok: bool
    period_ok: bool  # same start month and same end month, or both still open

    @property
    def complete(self) -> bool:
        return self.found and self.title_ok and self.period_ok


def score_experiences(
    expected: list[dict[str, Any]], evidence: list[EvidenceDraft], as_of: date
) -> list[ExperienceScore]:
    """Each label takes the first unused experience that names its company; the title and the
    period are then judged apart, so a wrong date is not hidden behind a right company.

    The expected period goes through the same `parse_period` as the CV's, so "present" and
    month ends mean the same on both sides.
    """
    unused = [item for item in evidence if item.kind == "experience"]
    scores = []
    for label in expected:
        # A job with no employer (freelance) has company "": it is matched by its title.
        name = label["company"] or label["title"]
        wanted_key = _key(name)
        match = next((item for item in unused if wanted_key in _key(item.name)), None)
        if match is None:
            scores.append(ExperienceScore(name, False, False, False))
            continue
        unused.remove(match)
        wanted = parse_period(label["start"], label["end"], as_of)
        scores.append(
            ExperienceScore(
                name,
                found=True,
                title_ok=_key(label["title"]) in _key(match.name),
                period_ok=wanted is not None and match.periods == [wanted],
            )
        )
    return scores


def skill_recall(expected: list[str], evidence: list[EvidenceDraft]) -> tuple[int, int]:
    """(skills found, skills expected)."""
    read = {_key(item.name) for item in evidence if item.kind == "skill"}
    return sum(_key(name) in read for name in expected), len(expected)


def language_recall(
    expected: list[dict[str, Any]], evidence: list[EvidenceDraft]
) -> tuple[int, int]:
    read = {item.language for item in evidence if item.kind == "language"}
    return sum(label["language"] in read for label in expected), len(expected)


def citizenships_match(expected: list[str], stated: list[str]) -> bool:
    return sorted(expected) == sorted(stated)


def draft_items(draft: CvProfileDraft) -> list[tuple[str, str]]:
    """(name, quote) of everything the model proposed."""
    return [
        *((f"{j.title} {j.company}", j.quote) for j in draft.experiences),
        *((s.name, s.quote) for s in draft.skills),
        *((o.name, o.quote) for o in draft.other_items),
        *((lang.name, lang.quote) for lang in draft.languages),
    ]


def quote_rate(draft: CvProfileDraft, cv_text: str) -> tuple[int, int]:
    """(proposed items whose quote is in the CV, proposed items): the prompt's quality."""
    items = draft_items(draft)
    return sum(contains_verbatim(quote, cv_text) for _, quote in items), len(items)


def leaks(personal: list[str], texts: list[tuple[str, str]]) -> list[str]:
    """The personal identifiers found in any name or quote. Run it on the raw draft for the
    diagnostic and on the kept evidence for the gate, which must be empty."""
    haystack = " ".join(_alnum(name) + " " + _alnum(quote) for name, quote in texts)
    return [value for value in personal if _alnum(value) in haystack]


def evidence_items(evidence: list[EvidenceDraft]) -> list[tuple[str, str]]:
    return [(item.name, item.quote) for item in evidence]
