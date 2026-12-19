"""A decision list judged with today's profile, when the user asks for it.

A search never judges again a job the user decided on (its run would count it among the
search's results), so a saved or archived job kept the verdict of the profile it was judged
with, and "the best of my saved" compared fits of two profiles (Claude Desktop, 2026-12-19).
Judging the list asked, when it is asked, needs no source and no search: the jobs and their
extractions are stored, and only what the new profile touches is linked again.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.freshness import Cutoffs
from src.app.screening.listing import stale_decided_jobs
from src.app.search.runs import create_list_run, list_run, pending_jobs
from src.models.decisions import DecisionStatus


async def run_to_judge_list(
    session: AsyncSession,
    user_id: UUID,
    status: DecisionStatus,
    judged_hash: str,
    cutoffs: Cutoffs,
    now: datetime,
    claim_stale_seconds: int,
) -> UUID | None:
    """The run the host analyzes before the list is shown, or None to show it now.

    One run per list and profile: once it is done, a job that failed in it keeps its old
    verdict and badge rather than starting another run, which would loop. A run the host left
    with jobs still pending is handed out again."""
    stale = await stale_decided_jobs(session, user_id, status, judged_hash, cutoffs)
    if not stale:
        return None
    run = await list_run(session, user_id, status, judged_hash, now)
    if run is not None:
        return run.id if await pending_jobs(session, run.id) else None
    stale_before = now - timedelta(seconds=claim_stale_seconds)
    run = await create_list_run(session, user_id, status, judged_hash, stale, now, stale_before)
    return run.id
