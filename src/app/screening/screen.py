"""Screen one claimed job: extract its facts, locate it, judge eligibility, save the result."""

from dataclasses import dataclass, fields
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.eligibility.job_places import locate_job
from src.app.eligibility.rules import evaluate_eligibility
from src.app.jobs.extraction import posting_text
from src.app.screening.extract_batch import extract_one
from src.app.screening.results import record_failure, save_verdict
from src.db.models import Job
from src.models.profile import Constraints


@dataclass(frozen=True)
class ScreenStats:
    """What a call did; feeds the funnel counters of the run."""

    screened: int = 0  # jobs that got a verdict
    errors: int = 0  # jobs that failed, in extraction or after it (see `record_failure`)
    cache_hits: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: ScreenStats) -> ScreenStats:
        return ScreenStats(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))


async def screen_one(
    sessions: async_sessionmaker[AsyncSession],
    run_id: UUID,
    job_id: UUID,
    constraints: Constraints,
    judged_hash: str,
    now: datetime,
) -> ScreenStats:
    """Each verdict is saved as soon as it exists, in its own session: a round cut short by its
    time budget keeps every job it finished. Locating the job is a few lookups in the GeoNames
    table and eligibility is plain code, so neither costs an LLM call."""
    outcome = await extract_one(sessions, job_id)
    extracted = outcome.extracted
    async with sessions() as session:
        if extracted is None:
            await record_failure(session, run_id, job_id, outcome.error)
            await session.commit()
            return ScreenStats(errors=1)
        job = await session.get_one(Job, job_id)
        located = await locate_job(
            session,
            extracted.facts,
            posting_text(job),
            job.office_text,
            job.location_text,
            job.modality,
        )
        verdict = evaluate_eligibility(extracted.facts, constraints, outcome.declared, located)
        await save_verdict(session, run_id, job_id, verdict, judged_hash, now)
        await session.commit()
    if extracted.from_cache:
        return ScreenStats(screened=1, cache_hits=1)
    usage = extracted.usage
    return ScreenStats(
        screened=1, llm_calls=1, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens
    )
