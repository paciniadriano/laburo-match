"""`list_jobs`: one page of the jobs the user already has a verdict for.

Read it as the steps of the tool. Read-only: it never re-screens. A verdict computed with
another profile is left out and counted; the next search judges again what it still brings.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.listing import list_judged_jobs
from src.app.profile.store import load_judging_profile
from src.app.screening.screening_hash import screening_hash
from src.config.constants import LIST_JOBS_MAX_LIMIT
from src.core import clock
from src.models.listing import ListJobsResult, ListStatus


async def list_jobs_tool(
    session: AsyncSession,
    user_id: UUID,
    status: ListStatus = "all",
    limit: int = 20,
    offset: int = 0,
) -> ListJobsResult:
    # 1. The current profile tells which verdicts still apply and which titles go first.
    judging = await load_judging_profile(session, user_id)
    current_hash = screening_hash(judging.constraints, judging.target_roles, judging.exclusions)
    target_roles = judging.target_roles

    # 2. Read one page, within the size the host's context can take.
    limit = max(1, min(limit, LIST_JOBS_MAX_LIMIT))
    offset = max(0, offset)
    items, total, older_profile = await list_judged_jobs(
        session, user_id, status, limit, offset, current_hash, clock.now(), target_roles
    )

    # 3. Say whether there is more, and what the host should do with it.
    has_more = offset + len(items) < total
    return ListJobsResult(
        status=status,
        items=items,
        total=total,
        offset=offset,
        has_more=has_more,
        next_step_hint=_hint(status, has_more, offset + len(items), older_profile),
        disclaimer=DISCLAIMER,
    )


def _hint(status: ListStatus, has_more: bool, next_offset: int, older_profile: int) -> str:
    what = (
        "These jobs were left out automatically; each reason says why."
        if status == "filtered"
        else "Show these jobs with their reason and apply link. Use the job_id of each one."
    )
    page = (
        f"Call list_jobs with offset={next_offset} for the next page."
        if has_more
        else "This is the last page: there are no more jobs in this list."
    )
    hint = f"{what} {page}"
    if older_profile:
        hint += (
            f" {older_profile} jobs were judged with your previous profile and are not shown; "
            "call search_jobs to judge again the ones that still match."
        )
    return hint
