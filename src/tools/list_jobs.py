"""`list_jobs`: one page of the jobs the user already has a verdict for.

Read it as the steps of the tool. It never re-screens: a verdict computed with another profile
is left out and counted, and the next search judges again what it still brings. It only
confirms with their source the jobs that must be confirmed to be shown (Get on Board, daily).
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.freshness import unseen_cutoffs
from src.app.profile.store import load_judging_profile
from src.app.screening.listing import list_judged_jobs
from src.app.screening.screening_hash import screening_hash
from src.app.search.fetch import refresh_before_showing
from src.app.search.plan import source_query
from src.config.constants import LIST_JOBS_DEFAULT_LIMIT, LIST_JOBS_MAX_LIMIT
from src.config.settings import Settings
from src.core import clock
from src.models.listing import ListJobsResult, ListStatus
from src.sources.base import JobSource


async def list_jobs_tool(
    session: AsyncSession,
    sources: list[JobSource],
    settings: Settings,
    user_id: UUID,
    status: ListStatus = "all",
    limit: int = LIST_JOBS_DEFAULT_LIMIT,
    offset: int = 0,
) -> ListJobsResult:
    # 1. The current profile tells which verdicts still apply, which jobs are too old to show
    #    and which titles go first.
    judging = await load_judging_profile(session, user_id)
    current_hash = screening_hash(judging)
    target_roles = judging.target_roles
    now = clock.now()

    # 2. Confirm with their source the jobs that must be confirmed to be shown.
    query = source_query(target_roles, judging.constraints)
    warnings = await refresh_before_showing(session, sources, query, now)

    # 3. Read one page, within the size the host's context can take.
    limit = max(1, min(limit, LIST_JOBS_MAX_LIMIT))
    offset = max(0, offset)
    page = await list_judged_jobs(
        session,
        user_id,
        status,
        limit,
        offset,
        current_hash,
        now,
        target_roles,
        unseen_cutoffs(sources, now),
        judging.exclusions.max_job_age_days or settings.job_max_age_days,
    )

    # 4. Say whether there is more, and what the host should do with it.
    has_more = offset + len(page.items) < page.total
    hint = _hint(status, has_more, offset + len(page.items), page.older_profile, page.new_total)
    return ListJobsResult(
        status=status,
        items=page.items,
        total=page.total,
        new_total=page.new_total,
        offset=offset,
        has_more=has_more,
        next_step_hint=hint + _not_listed(page.no_longer_listed, warnings),
        disclaimer=DISCLAIMER,
    )


def _not_listed(count: int, warnings: list[str]) -> str:
    if not count:
        return ""
    why = (
        f"their source could not confirm them ({'; '.join(warnings)})"
        if warnings
        else "their source no longer lists them"
    )
    return f" {count} jobs are not shown because {why}."


def _hint(
    status: ListStatus, has_more: bool, next_offset: int, older_profile: int, new_total: int
) -> str:
    what = (
        "These jobs were left out automatically; each reason says why."
        if status == "filtered"
        else "Show each card: title, company, source, whether they may apply with its quote, "
        "fit band and fit_summary, badges, apply link. Use the job_id of each one."
    )
    if new_total:
        what += f" {new_total} are new since the searches before: say which ones (new=true)."
    page = (
        f"Call list_jobs with offset={next_offset} for the next page."
        if has_more
        else "This is the last page: there are no more jobs in this list."
    )
    hint = f"{what} {page}"
    if older_profile:
        hint += (
            f" {older_profile} jobs were judged with your previous profile and are not shown; "
            "the next search judges again the ones it still finds (a job of a role the user "
            "dropped is not searched any more)."
        )
    return hint
