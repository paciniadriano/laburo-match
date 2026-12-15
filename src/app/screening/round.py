"""A screening round: workers take the run's next jobs, most relevant first, until time is up.

The user waits about 30 seconds for the first results at most, so a round is bounded by time,
not by a number of jobs. Two kinds of job share it: one already extracted takes milliseconds
(plus a short linking call when its requirements are new to the user), one that needs its
extraction takes 8-13 s. So the round opens with one wave that takes the most relevant jobs,
one per worker, whatever their kind, and from then on a free worker takes a job that needs
extraction only while there is time left to finish it (`extraction_seconds`), and otherwise
only jobs already extracted. A job that could not finish would be cut at the deadline and its
call paid for nothing.

Each verdict is saved the moment it exists. A round takes a job once: one that fails waits for
the next round, where it gets its second and last attempt. When the time is up, the jobs still
in flight go back to the queue, and the cut counts as an attempt only for a job of the opening
wave, which had the whole round: one that cannot finish even then would otherwise be paid for
and cut in every round. A job taken later was not at fault; the next round's wave, which takes
the most relevant jobs still waiting, gives it the whole round. The round ends early when no
worker finds anything it may take.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.jobs.extraction import extraction_version
from src.app.profile.store import JudgingProfile
from src.app.screening.claims import claim_jobs, release_after_cancel
from src.app.screening.results import record_failure
from src.app.screening.screen import ScreenStats, screen_one
from src.core.progress import Progress, no_progress

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoundLimits:
    seconds: float  # the round's deadline: nothing is still running after it
    workers: int  # jobs screened at the same time (`LLM_CONCURRENCY`)
    max_jobs: int  # a safety stop on the jobs one round may take
    stale_after_seconds: int  # claims older than this belong to a call that died
    extraction_seconds: float  # a job needing extraction starts only with this much time left


async def _record_crash(
    sessions: async_sessionmaker[AsyncSession], run_id: UUID, job_id: UUID, error: Exception
) -> None:
    # The traceback stays in the server log: the row keeps only the class name, so a bug in the
    # rules or in saving is visible to whoever runs the server, never silently "a failed job".
    logger.error(
        "screening crashed",
        extra={"job_id": str(job_id)},
        exc_info=(type(error), error, error.__traceback__),
    )
    async with sessions() as session:
        await record_failure(session, run_id, job_id, type(error).__name__)
        await session.commit()


async def _give_back(
    sessions: async_sessionmaker[AsyncSession], run_id: UUID, job_id: UUID, counted: bool
) -> None:
    """Return an unfinished job to the queue; `counted` keeps the attempt (and ends the job
    `failed` once it has used them all). Shielded like `release_after_cancel`: a host that
    cancels meanwhile must not leave the job claimed until its claim goes stale."""
    if not counted:
        await release_after_cancel(sessions, run_id, [job_id])
        return
    with anyio.CancelScope(shield=True):
        async with sessions() as session:
            await record_failure(session, run_id, job_id, "RoundDeadline")
            await session.commit()


async def screen_round(
    sessions: async_sessionmaker[AsyncSession],
    run_id: UUID,
    user_id: UUID,
    judging: JudgingProfile,
    judged_hash: str,
    limits: RoundLimits,
    now: datetime,
    progress: Progress = no_progress,
) -> ScreenStats:
    # Real elapsed time on purpose: this is how long the user waits, not business time.
    deadline = anyio.current_time() + limits.seconds
    last_extraction_start = deadline - limits.extraction_seconds
    version = extraction_version()  # what "already extracted" means for this round
    room = [limits.max_jobs]  # jobs the round may still take, shared by every worker
    taken: set[UUID] = set()  # every job this round claimed, so none is taken twice
    results: list[ScreenStats] = []
    judged = [0]  # jobs of this round with a verdict saved, for the progress line

    async def claim(limit: int, any_kind: bool) -> list[UUID]:
        limit = min(limit, room[0])
        if limit <= 0 or anyio.current_time() >= deadline:
            return []
        room[0] -= limit  # reserved before the await, so workers together never pass `max_jobs`
        extracted_with = None if any_kind else version
        async with sessions() as session:
            claimed = await claim_jobs(
                session,
                run_id,
                user_id,
                limit,
                now,
                limits.stale_after_seconds,
                extracted_with,
                skip=frozenset(taken),
            )
            await session.commit()  # visible to other calls before the slow work begins
        room[0] += limit - len(claimed)
        taken.update(claimed)
        return claimed

    async def screen(job_id: UUID, opening: bool) -> None:
        cut = anyio.move_on_after(deadline - anyio.current_time())
        finished = False
        try:
            with cut:
                try:
                    results.append(
                        await screen_one(
                            sessions, run_id, user_id, job_id, judging, judged_hash, now
                        )
                    )
                except Exception as error:
                    # A crash outside extraction (rules, saving) is this job's failed attempt,
                    # never the call's: one poison job must not block the run.
                    await _record_crash(sessions, run_id, job_id, error)
                    results.append(ScreenStats(errors=1))
                finished = True
            if finished:
                judged[0] += 1
                # Of the jobs taken so far: later claims raise the total, never past the round.
                await progress(f"Checked {judged[0]} of {len(taken)} jobs…", judged[0], len(taken))
        finally:
            if not finished:
                # `cancelled_caught` is set only when the round's own deadline cut the job; a
                # host cancelling the call is never the job's fault.
                await _give_back(sessions, run_id, job_id, cut.cancelled_caught and opening)
                if cut.cancelled_caught:
                    results.append(ScreenStats(cuts=1))

    async def work(first: UUID) -> None:
        job_id: UUID | None = first
        while job_id is not None:
            await screen(job_id, opening=job_id == first)
            # Finding nothing stops only this worker; the round ends when every worker has.
            next_jobs = await claim(1, any_kind=anyio.current_time() <= last_extraction_start)
            job_id = next_jobs[0] if next_jobs else None

    # The opening wave is one claim: a query per worker would ask the pool for that many
    # connections at the same instant.
    async with anyio.create_task_group() as group:
        for job_id in await claim(limits.workers, any_kind=True):
            group.start_soon(work, job_id)
    return sum(results, ScreenStats())
