"""Read the jobs a user already has a verdict for, one page of cards at a time.

Each job is shown with the user's most recent finished row across all their runs, so a job
seen in several searches appears once, with its latest judgement. A latest verdict made with
another profile is left out and only counted: the next search judges again whatever it still
brings, and what it no longer brings (a role the user dropped) should stop showing. So is a job
its source no longer lists (see `freshness`), and one past the profile's maximum age.

A card is `new` when it arrived with the user's latest search that brought new jobs: a search
that only judged known jobs again (after the user answered questions) must not take the mark
away from jobs they have not seen yet. Nothing is new on the user's first search.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.app.jobs.freshness import Cutoffs, still_listed
from src.app.screening.cards import job_card
from src.core.job_age import too_old
from src.core.job_order import most_useful_first
from src.db.models import Job, RunJob, SearchRun
from src.models.job_card import JobCard
from src.models.listing import ListStatus


@dataclass(frozen=True)
class JudgedPage:
    items: list[JobCard]
    total: int  # in this status, all pages
    new_total: int  # cards marked new, all pages
    older_profile: int  # left out: judged with another profile
    no_longer_listed: int  # left out: their source has not confirmed them recently enough


async def list_judged_jobs(
    session: AsyncSession,
    user_id: UUID,
    status: ListStatus,
    limit: int,
    offset: int,
    current_hash: str,
    now: datetime,
    target_roles: tuple[str, ...] = (),
    cutoffs: Cutoffs | None = None,
    max_age_days: int | None = None,
) -> JudgedPage:
    """One page of jobs in `status`, with what was left out and why.

    `all`: most useful first (`core.job_order`). `filtered`: the newest first.
    """
    latest = (
        select(RunJob)
        .ext(distinct_on(RunJob.job_id))
        .where(RunJob.user_id == user_id, RunJob.status == "done")
        .order_by(RunJob.job_id, RunJob.screened_at.desc().nulls_last())
        .subquery()
    )
    row = aliased(RunJob, latest)
    left_out = or_(row.prefilter_reason != "", row.eligibility == "not_eligible")
    in_status = left_out if status == "filtered" else ~left_out

    rows = await session.execute(
        select(row, Job)
        .join(Job, Job.id == row.job_id)
        .where(in_status, row.screening_hash == current_hash)
    )
    older_profile = await session.scalar(
        select(func.count())
        .select_from(latest)
        .where(in_status, latest.c.screening_hash != current_hash)
    )
    # Ordered in Python: title relevance (the last tiebreak) is not something SQL can compute.
    # A user has at most a few hundred judged jobs, so reading them all to sort one page is cheap.
    judged = [
        (run_job, job)
        for run_job, job in rows.all()
        if max_age_days is None or not too_old(job.posted_at, job.first_seen_at, now, max_age_days)
    ]
    listed = [
        pair for pair in judged if still_listed(pair[1].source, pair[1].last_seen_at, cutoffs or {})
    ]
    ordered = sorted(listed, key=lambda pair: _order(*pair, status, target_roles))
    new_ids = (
        await _newest_batch(session, user_id, [job.id for _, job in ordered])
        if status == "all"
        else set()
    )
    page = ordered[offset : offset + limit]
    items = [job_card(run_job, job, new=job.id in new_ids) for run_job, job in page]
    return JudgedPage(
        items, len(ordered), len(new_ids), older_profile or 0, len(judged) - len(listed)
    )


async def _newest_batch(session: AsyncSession, user_id: UUID, job_ids: list[UUID]) -> set[UUID]:
    """Of `job_ids`, the ones the user's latest search that brought any of them judged first.

    Empty when that search is the user's first: on a first search every job would be "new".
    """
    if not job_ids:
        return set()
    first_search = await session.execute(
        select(RunJob.job_id, SearchRun.id, SearchRun.created_at)
        .join(SearchRun, SearchRun.id == RunJob.run_id)
        .where(
            RunJob.user_id == user_id,
            RunJob.status == "done",
            RunJob.job_id.in_(job_ids),
            SearchRun.kind == "search",
        )
        .order_by(RunJob.job_id, SearchRun.created_at)
        .ext(distinct_on(RunJob.job_id))
    )
    first_run = {job_id: (run_id, created) for job_id, run_id, created in first_search.all()}
    if not first_run:
        return set()
    newest_run, newest_at = max(first_run.values(), key=lambda run: run[1])
    earliest_search = await session.scalar(
        select(func.min(SearchRun.created_at)).where(
            SearchRun.user_id == user_id, SearchRun.kind == "search"
        )
    )
    if newest_at == earliest_search:
        return set()
    return {job_id for job_id, (run_id, _) in first_run.items() if run_id == newest_run}


def _order(
    run_job: RunJob, job: Job, status: ListStatus, target_roles: tuple[str, ...]
) -> tuple[tuple[int, int, float, int], str, str]:
    """`filtered`: the newest first. `all`: as `core.job_order` says."""
    if status == "filtered":
        newest = -(job.posted_at.timestamp() if job.posted_at else 0.0)
        return (0, 0, newest, 0), job.title, str(job.id)
    key = most_useful_first(
        run_job.eligibility, run_job.fit_band, job.posted_at, job.title, target_roles
    )
    return key, job.title, str(job.id)
