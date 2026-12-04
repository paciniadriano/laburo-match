"""Turn the state of a run into what `screen_batch` returns: the best jobs judged so far."""

from typing import Any
from uuid import UUID

from sqlalchemy import Select, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.freshness import Cutoffs, still_listed
from src.app.matching.card_text import fit_badges, fit_summary
from src.app.matching.common_gaps import common_gaps
from src.config.constants import SHORTLIST_SIZE
from src.core.job_order import most_useful_first
from src.db.models import Job, RunJob, SearchRun
from src.models.matching import Gap
from src.models.screening import JobCard, ScreenBatchResult
from src.sources.registry import source_label


def _hint_partial(remaining: int) -> str:
    return (
        f"Show these results to the user now. {remaining} jobs are not checked yet: offer to "
        "check more, and call screen_batch again with the same run_id only if the user wants "
        "it. Use the job_id of each card."
    )


_HINT_DONE = (
    "Every job of this search is checked: there are no more to check. Present the shortlist "
    "with its quotes and the disclaimer, ask the profile questions once, and tell the user how "
    "many jobs could not be processed, if any. Use the job_id of each card. If the user asks "
    "for more: list_jobs shows every judged job; new postings need a new search later."
)


async def _counts(session: AsyncSession, query: Select[Any, int], group_by: Any) -> dict[Any, int]:
    """Rows of (value, count) as a dict. `dict(result)` would not work: a result has `keys()`."""
    rows = await session.execute(query.group_by(group_by))
    return {value: count for value, count in rows.all()}


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


async def build_screen_result(
    session: AsyncSession,
    run_id: UUID,
    target_roles: tuple[str, ...] = (),
    cutoffs: Cutoffs | None = None,
    source_warnings: tuple[str, ...] | list[str] = (),
    asked_before: set[str] | None = None,
) -> ScreenBatchResult:
    """`target_roles` are the roles the search looked for: closer titles go first. A job its
    source no longer confirms (`cutoffs`) never becomes a card. `asked_before` holds the
    common gaps earlier searches asked, never asked again."""
    # Rows a prefilter already discarded are `done` too, but nobody screened them.
    screening_rows = RunJob.prefilter_reason == ""
    by_status = await _counts(
        session,
        select(RunJob.status, func.count()).where(RunJob.run_id == run_id, screening_rows),
        RunJob.status,
    )
    processed = by_status.get("done", 0)
    failed = by_status.get("failed", 0)
    remaining = by_status.get("pending", 0) + by_status.get("processing", 0)

    totals = await _counts(
        session,
        select(RunJob.eligibility, func.count()).where(
            RunJob.run_id == run_id, RunJob.status == "done", screening_rows
        ),
        RunJob.eligibility,
    )
    open_jobs = await _open_jobs(session, run_id, target_roles, cutoffs or {})
    gaps = common_gaps(
        ([Gap.model_validate(gap) for gap in run_job.gaps] for run_job, _ in open_jobs),
        asked_before or set(),
    )
    hint = _hint_partial(remaining) if remaining else _HINT_DONE
    if gaps:
        hint += (
            " Ask the common_gaps questions once, together with the profile questions; what the "
            "user has goes to update_profile as evidence, and the next search judges again."
        )
    if source_warnings:  # the jobs it could not confirm are left out of the shortlist
        hint += (
            f" Some jobs could not be confirmed with their source: {'; '.join(source_warnings)}."
        )
    return ScreenBatchResult(
        status="partial" if remaining else "done",
        processed=processed,
        failed=failed,
        remaining=remaining,
        next_step_hint=hint,
        shortlist=[_card(run_job, job) for run_job, job in open_jobs[:SHORTLIST_SIZE]],
        eligible_total=totals.get("eligible", 0),
        doubtful_total=totals.get("doubtful", 0),
        discarded=await _discarded(session, run_id, totals.get("not_eligible", 0)),
        profile_questions=await _profile_questions(session, run_id),
        common_gaps=gaps,
        new_since_last_search=await _new_since_last_search(session, run_id),
        disclaimer=DISCLAIMER,
    )


async def _open_jobs(
    session: AsyncSession, run_id: UUID, target_roles: tuple[str, ...], cutoffs: Cutoffs
) -> list[tuple[RunJob, Job]]:
    """The judged jobs the user may apply to and their source still lists, in the order of
    `core.job_order`; the search's own order settles a last tie. The shortlist is the head of
    this list; the common gaps count over all of it."""
    rows = await session.execute(
        select(RunJob, Job)
        .join(Job, Job.id == RunJob.job_id)
        .where(
            RunJob.run_id == run_id,
            RunJob.status == "done",
            RunJob.eligibility.in_(("eligible", "doubtful")),
        )
    )

    def order(pair: tuple[RunJob, Job]) -> tuple[tuple[int, int, float, int], int]:
        run_job, job = pair
        key = most_useful_first(
            run_job.eligibility, run_job.fit_band, job.posted_at, job.title, target_roles
        )
        return key, run_job.position

    listed = [
        (run_job, job)
        for run_job, job in rows.all()
        if still_listed(job.source, job.last_seen_at, cutoffs)
    ]
    return sorted(listed, key=order)


def _card(run_job: RunJob, job: Job) -> JobCard:
    """The verdict's and the job's notes come first (office, hours, works for a client), then
    the fit's (seniority, qualifiers)."""
    gaps = [Gap.model_validate(gap) for gap in run_job.gaps]
    return JobCard(
        job_id=str(job.id),
        title=job.title,
        company=job.company,
        source=source_label(job.source),
        eligibility="eligible" if run_job.eligibility == "eligible" else "doubtful",
        reason=run_job.eligibility_reason,
        quotes=run_job.eligibility_quotes,
        recruiter_questions=run_job.recruiter_questions,
        fit_band=run_job.fit_band,  # pyright: ignore[reportArgumentType]
        fit_summary=fit_summary(run_job.requirements_met, run_job.requirements_scored, gaps),
        badges=[*run_job.flags, *fit_badges(run_job.seniority_fit, gaps)],
        apply_url=job.apply_url or job.url,
        posted_at=job.posted_at,
    )


async def _discarded(session: AsyncSession, run_id: UUID, not_eligible: int) -> dict[str, int]:
    """Prefilter discards by reason, plus the jobs screening found not eligible."""
    counts = await _counts(
        session,
        select(RunJob.prefilter_reason, func.count()).where(
            RunJob.run_id == run_id, RunJob.prefilter_reason != ""
        ),
        RunJob.prefilter_reason,
    )
    if not_eligible:
        counts["not_eligible"] = not_eligible
    return counts


async def _new_since_last_search(session: AsyncSession, run_id: UUID) -> int | None:
    """Open jobs of this run that no other run of the user had judged; None when the user has
    no earlier search to compare with. A job judged again because the profile changed is not
    new, and one an earlier search left in its queue unjudged is: the user never saw it."""
    run = await session.get_one(SearchRun, run_id)
    earlier_search = await session.scalar(
        select(
            exists().where(
                SearchRun.user_id == run.user_id,
                SearchRun.kind == "search",
                SearchRun.id != run_id,
            )
        )
    )
    if not earlier_search:
        return None
    other = aliased(RunJob)
    judged_before = exists().where(
        other.user_id == run.user_id,
        other.job_id == RunJob.job_id,
        other.run_id != run_id,
        other.status == "done",
    )
    return await session.scalar(
        select(func.count()).where(
            RunJob.run_id == run_id,
            RunJob.status == "done",
            RunJob.eligibility.in_(("eligible", "doubtful")),
            ~judged_before,
        )
    )


async def _profile_questions(session: AsyncSession, run_id: UUID) -> list[str]:
    rows = await session.scalars(
        select(RunJob.profile_questions)
        .where(RunJob.run_id == run_id, RunJob.status == "done")
        .order_by(RunJob.position)
    )
    return _unique([question for questions in rows for question in questions])
