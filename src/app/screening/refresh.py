"""The user's verdict on one job, judged with the profile they have today.

A verdict is stored with the fingerprint of the profile it was made with (`screening_hash`).
When the profile has changed since, or the user never had the job judged, the job is judged
again now, alone, as a `single` run: every verdict lives in `run_jobs`, so there is one way to
read them. It is cheap: the extraction and the split belong to the job and are cached, and only
the atoms the new evidence touches are linked again.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import JudgingProfile, load_judging_profile
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screening_hash import screening_hash
from src.app.search.runs import create_single_run
from src.config.constants import EXTRACTION_EXPECTED_SECONDS
from src.config.settings import Settings
from src.core.errors import JobNotFoundError, JobNotJudgedError
from src.db.models import Job, RunJob


@dataclass(frozen=True)
class Judgement:
    row: RunJob  # the verdict, `done`, made with the current profile
    job: Job
    judging: JudgingProfile  # the profile it was made with: the caller's evidence and rules
    judged_now: bool  # False when a stored verdict was still current


async def visible_job(session: AsyncSession, user_id: UUID, job_id: str) -> Job:
    """A job from a source (shared by everyone) or one this user pasted. Anything else, and an
    id that is not a UUID (a card position, say), is reported as not found: someone else's
    pasted job is private, and its existence is not the caller's business."""
    try:
        parsed = UUID(job_id)
    except ValueError:
        raise JobNotFoundError() from None
    job = await session.get(Job, parsed)
    if job is None or job.owner_user_id not in (None, user_id):
        raise JobNotFoundError()
    return job


async def judge_with_current_profile(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    user_id: UUID,
    job_id: str,
    now: datetime,
) -> Judgement:
    # 1. The job must be one the user may see, and the profile complete enough to judge with.
    async with sessions() as session:
        job = await visible_job(session, user_id, job_id)
        judging = await load_judging_profile(session, user_id)
        judged_hash = screening_hash(judging)
        current = await _latest_verdict(session, user_id, job.id, judged_hash)
        if current is not None:
            return Judgement(current, job, judging, judged_now=False)
        # 2. Nothing current: a run of this one job, committed before the slow work starts.
        run = await create_single_run(session, user_id, job.id, now)
        await session.commit()

    # 3. The same round a search uses, for one job: claims, deadline, failures and a host
    #    cancel behave exactly as they do there.
    limits = RoundLimits(
        seconds=settings.screen_round_seconds,
        workers=1,
        max_jobs=1,
        stale_after_seconds=settings.claim_stale_seconds,
        extraction_seconds=EXTRACTION_EXPECTED_SECONDS,
    )
    await screen_round(sessions, run.id, user_id, judging, judged_hash, limits, now)

    async with sessions() as session:
        row = await session.get_one(RunJob, (run.id, job.id))
    if row.status != "done":  # failed or cut: the next ask makes another run
        raise JobNotJudgedError()
    return Judgement(row, job, judging, judged_now=True)


async def _latest_verdict(
    session: AsyncSession, user_id: UUID, job_id: UUID, judged_hash: str
) -> RunJob | None:
    """The newest verdict on the job made with this profile, prefilter discards included: a
    job the prefilter left out for this profile is still left out."""
    return await session.scalar(
        select(RunJob)
        .where(
            RunJob.user_id == user_id,
            RunJob.job_id == job_id,
            RunJob.status == "done",
            RunJob.screening_hash == judged_hash,
        )
        .order_by(RunJob.screened_at.desc())
        .limit(1)
    )
