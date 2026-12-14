"""Screen one claimed job: extract its facts, locate it, judge eligibility, match it against the
user's evidence, save the result."""

from dataclasses import dataclass, fields
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.eligibility.job_places import locate_job
from src.app.eligibility.rules import evaluate_eligibility
from src.app.jobs.extraction import posting_text
from src.app.matching.job_match import match_job
from src.app.profile.store import JudgingProfile
from src.app.screening.extract_batch import extract_one
from src.app.screening.results import record_failure, save_verdict
from src.db.models import Job


@dataclass(frozen=True)
class ScreenStats:
    """What a call did; feeds the funnel counters of the run."""

    screened: int = 0  # jobs that got a verdict
    errors: int = 0  # jobs that failed, in extraction or after it (see `record_failure`)
    cuts: int = 0  # jobs the round's deadline cut, whether the cut counted as an attempt or not
    cache_hits: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    requirements: int = 0  # of the jobs matched; see `MatchWork`
    requirements_by_code: int = 0
    atoms_linked: int = 0
    atoms_asked: int = 0

    def __add__(self, other: ScreenStats) -> ScreenStats:
        return ScreenStats(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))


async def screen_one(
    sessions: async_sessionmaker[AsyncSession],
    run_id: UUID,
    user_id: UUID,
    job_id: UUID,
    judging: JudgingProfile,
    judged_hash: str,
    now: datetime,
) -> ScreenStats:
    """Each verdict is saved as soon as it exists, in its own session: a round cut short by its
    time budget keeps every job it finished. Locating the job is a few lookups in the GeoNames
    table and eligibility is plain code, so neither costs an LLM call. Only a job the user may
    apply to is matched: a `not_eligible` one is never a card, so its fit would be money spent
    on nothing."""
    outcome = await extract_one(sessions, job_id)
    extracted = outcome.extracted
    if extracted is None:
        async with sessions() as session:
            await record_failure(session, run_id, job_id, outcome.error)
            await session.commit()
        return ScreenStats(errors=1)

    async with sessions() as session:
        job = await session.get_one(Job, job_id)
        located = await locate_job(
            session,
            extracted.facts,
            posting_text(job),
            job.office_text,
            job.location_text,
            job.modality,
        )
        verdict = evaluate_eligibility(
            extracted.facts, judging.constraints, outcome.declared, located
        )
        match = None
        if verdict.verdict != "not_eligible":
            match = await match_job(
                session,
                user_id,
                job,
                extracted,
                judging.evidence,
                judging.seniority,
                now.date(),
                judging.avoided_stack,
            )
        await save_verdict(
            session,
            run_id,
            job_id,
            verdict,
            match,
            judged_hash,
            now,
        )
        await session.commit()

    extraction = ScreenStats(screened=1, cache_hits=1)
    if not extracted.from_cache:
        extraction = ScreenStats(
            screened=1,
            llm_calls=1,
            input_tokens=extracted.usage.input_tokens,
            output_tokens=extracted.usage.output_tokens,
        )
    if match is None:
        return extraction
    return extraction + ScreenStats(
        llm_calls=match.llm_calls,
        input_tokens=match.usage.input_tokens,
        output_tokens=match.usage.output_tokens,
        requirements=match.work.requirements,
        requirements_by_code=match.work.by_code,
        atoms_linked=match.work.atoms_linked,
        atoms_asked=match.work.atoms_asked,
    )
