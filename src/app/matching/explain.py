"""The words of `explain_match`: a requirements table and what the posting leaves unsaid.

Built in code from the levels and the extraction, so an explanation costs no LLM call and says
the same thing every time. The levels come from `level_job`, the very computation behind the
card's band, so the table can never contradict the card.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.extraction import extract_job_facts
from src.app.matching.card_text import NO_REQUIREMENTS, fit_badges, fit_summary, level_badges
from src.app.matching.job_match import level_job
from src.config.constants import AVOIDED_STACK
from src.core.discard_text import discard_text
from src.db.models import Evidence, Job, RunJob
from src.models.explain import ExplainMatchResult, RequirementRow
from src.models.job_facts import JobFacts, Requirement
from src.models.matching import Gap, RequirementLevel
from src.sources.registry import source_label

# The reason codes the level code produces, in words. A code missing here shows as itself:
# ugly but true, and a test checks that every code the level code uses is listed.
REASON_TEXT: dict[str, str] = {
    "every_part_met": "Your profile covers every part of it",
    "shown_in_use": "Your CV shows it in use",
    "listed": "Your CV lists it",
    "years_enough": "Enough years in the jobs where you used it",
    "years_short": "Fewer years than asked, in the jobs where you used it",
    "years_not_shown": "Your CV shows it in use, but not for how many years",
    "listed_without_years": "Your CV lists it but shows no job where you used it",
    "listed_without_level": "Your CV lists it but cannot show the level asked",
    "weak_mention": "Your CV mentions it only as basic or coursework",
    "related_only": "Only something similar is in your profile",
    "no_evidence": "Not in your profile",
    "no_part_covered": "No part of it is in your profile",
    "some_parts_short": "Some parts are covered, others are not",
    "cefr_enough": "Your level is enough",
    "cefr_lower": "Your level is lower than asked",
    "self_assessed": "Your own estimate of your level, not a certificate",
    "language_absent": "Not among your languages",
    "language_level_unknown": "Your level in it is not known yet",
    "language_spoken": "You speak it; the posting names no level",
    "language_unreadable": "The language asked could not be read",
    "education_enough": "Your studies meet it",
    "education_lower": "Your studies are below the level asked",
    "education_absent": "No studies of that kind in your profile",
    "education_unfinished": "Your studies of that level are not finished",
    "education_status_unknown": "Whether you finished those studies is not known yet",
    "equivalent_experience": (
        "Your years in jobs that match this posting count as the equivalent experience it accepts"
    ),
    "no_minimum": "It asks for no minimum of years, so it is not scored",
    "relevant_years_enough": "Enough years in your jobs that match this posting",
    "relevant_years_short": "Fewer years than asked in your jobs that match this posting",
    "no_relevant_work": "None of your jobs matches the rest of this posting",
    "soft_skill": "A soft skill: a CV cannot show it, so it is not scored",
    "condition": "A condition of the job (travel, hours...), not scored",
    "not_assessable": "Could not be assessed",
}


@dataclass(frozen=True)
class Details:
    requirements: list[RequirementRow] = field(default_factory=list)
    not_stated: list[str] = field(default_factory=list)
    apply_email: str = ""  # verified verbatim against the posting at extraction
    is_job_posting: bool = True  # what the extraction said; a pasted text may be anything


async def details_of(
    sessions: async_sessionmaker[AsyncSession],
    user_id: UUID,
    job: Job,
    row: RunJob,
    evidence: Sequence[Evidence],
    today: date,
) -> Details:
    """The table and the silences of one judged job. A prefilter discard has neither: it was
    never extracted (a job left out for an avoided technology was, and has both). A job the
    user cannot apply to has no table: it was never matched. The LLM answers behind both are
    cached by the verdict just read, so this normally calls none."""
    if row.prefilter_reason not in ("", AVOIDED_STACK):
        return Details()
    async with sessions() as session:
        extracted = await extract_job_facts(session, job)
        levels = None
        if row.eligibility in ("eligible", "doubtful"):
            levels = (await level_job(session, user_id, job, extracted, evidence, today)).levels
        await session.commit()
    facts = extracted.facts
    return Details(
        requirements=requirement_rows(facts.requirements, levels, evidence) if levels else [],
        not_stated=not_stated(facts, job),
        apply_email=facts.apply_email,
        is_job_posting=facts.is_job_posting,
    )


def explanation(row: RunJob, job: Job, details: Details, hint: str) -> ExplainMatchResult:
    """The card's own words, then everything behind them."""
    gaps = [Gap.model_validate(gap) for gap in row.gaps]
    filtered_text = discard_text(row.prefilter_reason, row.prefilter_detail)
    return ExplainMatchResult(
        job_id=str(job.id),
        title=job.title,
        company=job.company,
        source=source_label(job.source),
        apply_url=job.apply_url or job.url,
        apply_email=details.apply_email,
        posted_at=job.posted_at,
        verdict=verdict_line(row, filtered_text),
        eligibility="filtered" if row.prefilter_reason else row.eligibility,  # pyright: ignore[reportArgumentType]
        eligibility_reason=filtered_text if row.prefilter_reason else row.eligibility_reason,
        quotes=row.eligibility_quotes,
        recruiter_questions=row.recruiter_questions,
        profile_questions=row.profile_questions,
        fit_band=row.fit_band,  # pyright: ignore[reportArgumentType]
        fit_summary=fit_summary(
            row.requirements_met,
            row.requirements_scored,
            gaps,
            matched=not row.prefilter_reason and row.eligibility in ("eligible", "doubtful"),
        ),
        badges=[*level_badges(job.title, job.declared_seniority), *row.flags, *fit_badges(gaps)],
        requirements=details.requirements,
        not_stated=details.not_stated,
        disclaimer=DISCLAIMER,
        next_step_hint=hint,
    )


def requirement_rows(
    requirements: Sequence[Requirement],
    levels: Sequence[RequirementLevel],
    evidence: Sequence[Evidence],
) -> list[RequirementRow]:
    """One row per requirement, in the posting's order."""
    names = {item.label: item.name for item in evidence}
    return [
        RequirementRow(
            requirement=requirement.text,
            quote=requirement.quote,
            necessity=requirement.required,
            level=level.level,
            why=REASON_TEXT.get(level.reason, level.reason),
            # A CV skill and a told one of the same name are two items, one name to the user.
            evidence=_unique(names.get(label, label) for label in level.evidence),
            argue_with=_unique(names.get(label, label) for label in level.related),
            years=_years(level.years, requirement.min_years, level.level),
            qualifier=requirement.qualifier,
        )
        for requirement, level in zip(requirements, levels, strict=True)
    ]


def not_stated(facts: JobFacts, job: Job) -> list[str]:
    """What the posting leaves unsaid, from fields the extraction really reads. Salary is not
    one of them: nothing extracts it, so its absence cannot be claimed."""
    modality = job.modality if job.modality != "unknown" else facts.work_modality
    silent: list[str] = []
    if modality == "unknown":
        silent.append("Whether the job is remote, hybrid or on-site")
    location_rules = [r for r in facts.restrictions if r.kind == "location"]
    if modality in ("remote", "unknown") and not location_rules and not job.residence_text:
        silent.append("From which countries you may work")
    if modality in ("hybrid", "onsite") and not facts.office_locations and not job.office_text:
        silent.append("Where the office is")
    if not facts.seniority and not job.declared_seniority:
        silent.append("The seniority it is for")
    if facts.requirements and all(r.required != "required" for r in facts.requirements):
        silent.append("Which requirements are mandatory")
    return silent


def verdict_line(row: RunJob, filtered_text: str) -> str:
    """May the user apply, and how well they fit, in one line."""
    if row.prefilter_reason == AVOIDED_STACK:
        return f"Left out of your list: {filtered_text} {_may_and_fit(row)}"
    if row.prefilter_reason:
        return f"Left out before screening: {filtered_text}"
    if row.eligibility == "not_eligible":
        return f"You cannot apply from where you are: {row.eligibility_reason}"
    return _may_and_fit(row)


def _may_and_fit(row: RunJob) -> str:
    may = "You may apply" if row.eligibility == "eligible" else "You may be able to apply"
    if row.fit_band is None:
        return f"{may}. {NO_REQUIREMENTS}"
    gaps = [Gap.model_validate(gap) for gap in row.gaps]
    summary = fit_summary(row.requirements_met, row.requirements_scored, gaps)
    return f"{may}; {row.fit_band} fit. {summary.rstrip('.')}."  # a requirement may end in "."


def _years(counted: float | None, asked: float, level: str) -> str:
    """Years counted of years asked. With none counted, "your CV does not show how many" only
    for a skill the CV does show: for a missing one it would suggest the user has it."""
    if not asked:
        return ""
    if counted is None:
        shown = "" if level == "missing" else "; your CV does not show how many"
        return f"asks for {asked:g} years{shown}"
    return f"{round(counted, 1):g} of {asked:g} years"


def _unique(names: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(names))
