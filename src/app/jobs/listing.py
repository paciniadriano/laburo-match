"""Read the jobs a user already has a verdict for, one page at a time.

Each job is shown with the user's most recent finished row across all their runs, so a job
seen in several searches appears once, with its latest judgement. A latest verdict made with
another profile is left out and only counted: the next search judges again whatever it still
brings, and what it no longer brings (a role the user dropped) should stop showing. So is a job
its source no longer lists (see `freshness`), and one past the profile's maximum age.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.freshness import Cutoffs, still_listed
from src.config.constants import PREFILTER_REASON_TEXT
from src.core.job_age import too_old
from src.core.job_order import most_useful_first
from src.db.models import Job, RunJob
from src.models.listing import ListedJob, ListStatus
from src.sources.registry import source_label


@dataclass(frozen=True)
class JudgedPage:
    items: list[ListedJob]
    total: int  # in this status, all pages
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

    `all`: most useful first, as in the shortlist (`core.job_order`). `filtered`: the newest
    first.
    """
    latest = (
        select(RunJob)
        .ext(distinct_on(RunJob.job_id))
        .where(RunJob.user_id == user_id, RunJob.status == "done")
        .order_by(RunJob.job_id, RunJob.screened_at.desc().nulls_last())
        .subquery()
    )
    row = latest.c
    left_out = or_(row.prefilter_reason != "", row.eligibility == "not_eligible")
    in_status = left_out if status == "filtered" else ~left_out

    rows = await session.execute(
        select(
            Job,
            row.prefilter_reason,
            row.eligibility,
            row.eligibility_reason,
            row.screened_at,
            row.fit_band,
        )  # fmt: skip
        .join(Job, Job.id == row.job_id)
        .where(in_status, row.screening_hash == current_hash)
    )
    older_profile = await session.scalar(
        select(func.count())
        .select_from(latest)
        .where(in_status, row.screening_hash != current_hash)
    )
    # Ordered in Python: title relevance (the last tiebreak) is not something SQL can compute.
    # A user has at most a few hundred judged jobs, so reading them all to sort one page is cheap.
    judged = [
        r
        for r in rows.all()
        if max_age_days is None
        or not too_old(r[0].posted_at, r[0].first_seen_at, now, max_age_days)
    ]
    listed = [r for r in judged if still_listed(r[0].source, r[0].last_seen_at, cutoffs or {})]
    ordered = sorted(listed, key=lambda r: _order(r[0], r[2], r[5], status, target_roles))
    page = ordered[offset : offset + limit]
    items = [
        _listed(job, prefilter, verdict, reason, screened_at, band, now)
        for job, prefilter, verdict, reason, screened_at, band in page
    ]
    return JudgedPage(items, len(ordered), older_profile or 0, len(judged) - len(listed))


def _order(
    job: Job,
    eligibility: str | None,
    fit_band: str | None,
    status: ListStatus,
    target_roles: tuple[str, ...],
) -> tuple[tuple[int, int, float, int], str, str]:
    """`filtered`: the newest first. `all`: as in the shortlist (`core.job_order`)."""
    if status == "filtered":
        newest = -(job.posted_at.timestamp() if job.posted_at else 0.0)
        return (0, 0, newest, 0), job.title, str(job.id)
    key = most_useful_first(eligibility, fit_band, job.posted_at, job.title, target_roles)
    return key, job.title, str(job.id)


def _listed(
    job: Job,
    prefilter_reason: str,
    eligibility: str,
    eligibility_reason: str,
    screened_at: datetime | None,
    fit_band: str | None,
    now: datetime,
) -> ListedJob:
    prefiltered = bool(prefilter_reason)
    return ListedJob(
        job_id=str(job.id),
        title=job.title,
        company=job.company,
        source=source_label(job.source),
        verdict="filtered" if prefiltered else eligibility,  # pyright: ignore[reportArgumentType]
        reason=PREFILTER_REASON_TEXT.get(prefilter_reason, prefilter_reason)
        if prefiltered
        else eligibility_reason,
        fit_band=fit_band,  # pyright: ignore[reportArgumentType]
        apply_url=job.apply_url or job.url,
        posted_at=job.posted_at,
        days_since_update=(now - screened_at).days if screened_at else 0,
        closed=job.closed_at is not None,
    )
