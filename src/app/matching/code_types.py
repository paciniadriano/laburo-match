"""Requirements that code resolves alone, without the LLM: languages, education, soft skills and
conditions.

Languages and studies are structured on both sides (an ISO code and a CEFR level; a degree
level and its outcome), so comparing them is arithmetic, not judgement. A CV cannot show a soft
skill, and a condition (travel, own equipment) is something to accept, not to have: neither is
scored.
"""

from collections.abc import Sequence

from src.db.models import Evidence
from src.models.job_facts import Requirement
from src.models.matching import RequirementLevel

CODE_TYPES = frozenset({"language", "education", "soft", "condition"})
CEFR_ORDER = ("A1", "A2", "B1", "B2", "C1", "C2")
# A course is not on the scale: it never satisfies a degree requirement.
EDUCATION_ORDER = ("secondary", "technical", "bachelor", "master", "doctorate")
# "A degree" without a level means studies beyond school.
UNSTATED_DEGREE = "technical"
# Years of work that stand for a degree when the posting accepts equivalent experience but
# names no number: the length of a bachelor's degree.
EQUIVALENT_EXPERIENCE_YEARS = 4.0


def code_level(
    requirement: Requirement, evidence: Sequence[Evidence], experience_years: float
) -> RequirementLevel:
    """The level of a requirement of a code-only type. `evidence` is the user's active
    evidence; `experience_years` their years of paid work, overlaps counted once."""
    if requirement.type == "language":
        return language_level(requirement, [e for e in evidence if e.kind == "language"])
    if requirement.type == "education":
        studies = [e for e in evidence if e.kind == "education"]
        return education_level(requirement, studies, experience_years)
    if requirement.type == "soft":
        return RequirementLevel(level="not_assessable", reason="soft_skill")
    if requirement.type == "condition":
        return RequirementLevel(level="not_assessable", reason="condition")
    raise ValueError(f"{requirement.type!r} is linked by the LLM, not resolved in code")


def language_level(requirement: Requirement, languages: Sequence[Evidence]) -> RequirementLevel:
    """Equal or higher CEFR level -> met; lower -> partial (small when one level short);
    the language absent -> missing. A self-assessed level is noted, never hidden."""
    if not requirement.language:
        return RequirementLevel(level="not_assessable", reason="language_unreadable")
    spoken = [e for e in languages if e.language == requirement.language]
    if not spoken:
        return RequirementLevel(level="missing", reason="language_absent")
    have = max(spoken, key=lambda e: _cefr_rank(e.cefr))
    labels = [have.label]
    self_assessed = have.level_source == "self_assessed"
    if not requirement.cefr:
        return RequirementLevel(level="met", reason="language_spoken", evidence=labels)
    if have.cefr is None:  # the CV names the language without a level: ask, never assume
        return RequirementLevel(level="partial", reason="language_level_unknown", evidence=labels)
    short = _cefr_rank(requirement.cefr) - _cefr_rank(have.cefr)
    if short <= 0:
        return RequirementLevel(
            level="met", reason="cefr_enough", evidence=labels, self_assessed=self_assessed
        )
    return RequirementLevel(
        level="partial",
        reason="cefr_lower",
        gap_size="small" if short == 1 else "large",
        evidence=labels,
        self_assessed=self_assessed,
    )


def education_level(
    requirement: Requirement, studies: Sequence[Evidence], experience_years: float
) -> RequirementLevel:
    """A completed degree at the level asked or above -> met; equivalent experience, when the
    posting accepts it, with enough years -> met; a degree at that level not (known to be)
    finished, or a finished lower one -> partial; nothing -> missing."""
    needed = _degree_rank(requirement.education_level or UNSTATED_DEGREE)
    degrees = [e for e in studies if e.education_level in EDUCATION_ORDER]
    completed = [e for e in degrees if e.education_status == "completed"]

    enough = [e.label for e in completed if _degree_rank(e.education_level) >= needed]
    if enough:
        return RequirementLevel(level="met", reason="education_enough", evidence=enough)
    if requirement.equivalent_experience_ok:
        years_needed = requirement.min_years or EQUIVALENT_EXPERIENCE_YEARS
        if experience_years >= years_needed:
            return RequirementLevel(
                level="met", reason="equivalent_experience", years=experience_years
            )

    unfinished = [
        e for e in degrees if e not in completed and _degree_rank(e.education_level) >= needed
    ]
    if unfinished:
        unknown = all(e.education_status in (None, "unknown") for e in unfinished)
        return RequirementLevel(
            level="partial",
            reason="education_status_unknown" if unknown else "education_unfinished",
            gap_size="small",
            evidence=[e.label for e in unfinished],
        )
    if completed:
        return RequirementLevel(
            level="partial",
            reason="education_lower",
            gap_size="small",
            evidence=[e.label for e in completed],
        )
    return RequirementLevel(level="missing", reason="education_absent")


def _cefr_rank(cefr: str | None) -> int:
    return CEFR_ORDER.index(cefr) if cefr in CEFR_ORDER else -1


def _degree_rank(level: str | None) -> int:
    return EDUCATION_ORDER.index(level) if level in EDUCATION_ORDER else -1
