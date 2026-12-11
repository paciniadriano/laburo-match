"""Requirements that code resolves alone, without the LLM: languages, education, soft skills,
conditions and an amount of work experience that names no subject.

Languages and studies are structured on both sides (an ISO code and a CEFR level; a degree
level and its outcome), so comparing them is arithmetic, not judgement. A CV cannot show a soft
skill, and a condition (travel, own equipment) is something to accept, not to have: neither is
scored. "5+ years of experience" says nothing the linker can link (it never sees years, and
there is no subject), so it answered either way from one run to the next; its subject is the
job itself, so the years are those of the user's jobs that the linker linked `direct` to the
job's other requirements.
"""

from collections.abc import Sequence
from datetime import date

from src.app.matching.levels import gap_size
from src.app.profile.evidence import intervals_of, union_years
from src.core.text import fold
from src.db.models import Evidence
from src.models.job_facts import Requirement
from src.models.matching import RequirementLevel

CODE_TYPES = frozenset({"language", "education", "soft", "condition"})
# The words an amount of experience is written with when it names no subject, folded (no
# accents, lowercase), in English, Spanish and Portuguese: "5+ years of professional
# experience", "0 a 3 años de experiencia", "mínimo 3 anos de experiência". "relevant" and
# "related" are here because the jobs counted are the ones related to this posting. Any other
# word ("5 years of Python experience") leaves the requirement to the linker.
_EXPERIENCE_WORDS = frozenset({"experience", "experiencia"})
_GENERAL_EXPERIENCE_WORDS = _EXPERIENCE_WORDS | frozenset(
    {
        # English
        *("year", "years", "yr", "yrs", "of", "a", "an", "at", "least", "minimum", "min"),
        *("more", "than", "over", "up", "to", "plus", "or", "and", "between", "total"),
        *("overall", "professional", "work", "working", "relevant", "related", "industry"),
        *("prior", "previous", "proven", "required"),
        *("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"),
        # Spanish and Portuguese, folded ("años" -> "anos", "mínimo" -> "minimo")
        *("ano", "anos", "de", "al", "menos", "mas", "hasta", "entre", "y", "o", "como"),
        *("minimo", "profesional", "laboral", "relevante", "comprobable", "requerida"),
        *("previa", "pelo", "ate", "e", "ou", "profissional", "comprovada", "anterior"),
        *("uno", "un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"),
        *("diez", "um", "dois", "quatro", "sete", "oito", "nove", "dez"),
    }
)


def resolved_in_code(requirement: Requirement) -> bool:
    """True for a requirement code levels alone, which is never split or linked."""
    return requirement.type in CODE_TYPES or is_general_experience(requirement)


def is_general_experience(requirement: Requirement) -> bool:
    """An amount of work experience with no subject: "10 years of experience"."""
    if requirement.type != "experience":
        return False
    words = fold(requirement.text).split()
    return any(word in _EXPERIENCE_WORDS for word in words) and all(
        word.isdigit() or word in _GENERAL_EXPERIENCE_WORDS for word in words
    )


def relevant_years(jobs: Sequence[Evidence], today: date) -> float:
    """Years of the given jobs, overlaps counted once."""
    intervals = [span for job in jobs for span in intervals_of(job, today)]
    return union_years(intervals) if intervals else 0.0


def general_experience_level(
    requirement: Requirement, relevant_jobs: Sequence[Evidence], today: date
) -> RequirementLevel:
    """No minimum ("0 to 3 years", "up to 2 years") asks for nothing, so it is not scored: the
    upper end is a level, which the seniority badge shows. Otherwise the years of the user's
    jobs linked to this posting's other requirements: enough -> met, some -> partial, none ->
    missing (the safe side when nothing else of the posting is linked)."""
    if not requirement.min_years:
        return RequirementLevel(level="not_assessable", reason="no_minimum")
    labels = [job.label for job in relevant_jobs]
    years = relevant_years(relevant_jobs, today)
    if not years:
        return RequirementLevel(level="missing", reason="no_relevant_work")
    if years >= requirement.min_years:
        return RequirementLevel(
            level="met", reason="relevant_years_enough", years=years, evidence=labels
        )
    return RequirementLevel(
        level="partial",
        reason="relevant_years_short",
        gap_size=gap_size(years, requirement.min_years),
        years=years,
        evidence=labels,
    )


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
    evidence; `experience_years` the years of their jobs linked to this posting's other
    requirements (`relevant_years`), overlaps counted once."""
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
