"""`list_jobs`: one page of the jobs the user already has a verdict for, or decided on.

Read it as the steps of the tool. It never re-screens: in `to_review` and `filtered` a verdict
computed with another profile is left out, the hint says when the profile changed after the
last search, and the next search judges again what it still brings; the decision lists show it
with a badge. It only confirms with their source the jobs that must be confirmed to be shown
(Get on Board, daily).
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.freshness import unseen_cutoffs
from src.app.profile.store import load_judging_profile
from src.app.screening.listing import JudgedPage, list_decided_jobs, list_judged_jobs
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
    status: ListStatus = "to_review",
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
    cutoffs = unseen_cutoffs(sources, now)
    page: JudgedPage
    if status in ("to_review", "filtered"):
        page = await list_judged_jobs(
            session,
            user_id,
            status,
            limit,
            offset,
            current_hash,
            now,
            target_roles,
            cutoffs,
            judging.exclusions.max_job_age_days or settings.job_max_age_days,
        )
    else:
        page = await list_decided_jobs(
            session, user_id, status, limit, offset, current_hash, cutoffs
        )

    # 4. Say whether there is more, and what the host should do with it.
    has_more = offset + len(page.items) < page.total
    hint = _hint(status, has_more, offset + len(page.items), page.profile_changed, page.new_total)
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


_CARDS = (
    "Show each card: title, company, source, whether they may apply with its quote, fit band "
    "and fit_summary, badges, apply link. Use the job_id of each one."
)
_DECIDED = (
    " A card with no_longer_listed=true is a job its source closed: show only its title and "
    "say the source no longer lists it."
)
_WHAT: dict[ListStatus, str] = {
    "to_review": f"{_CARDS} The user can save, discard or say they applied (record_decision).",
    "filtered": (
        "These jobs were left out automatically; each reason says why. If the user says a "
        "verdict is wrong, record their decision with eligibility_wrong=true."
    ),
    "saved": f"The jobs the user saved, the latest first. {_CARDS}{_DECIDED}",
    "applied": f"The jobs the user applied to, the latest first. {_CARDS}{_DECIDED}",
    "discarded": f"The jobs the user discarded, the latest first. {_CARDS}{_DECIDED}",
}


def _hint(
    status: ListStatus, has_more: bool, next_offset: int, profile_changed: bool, new_total: int
) -> str:
    what = _WHAT[status]
    if new_total:
        what += f" {new_total} are new since the searches before: say which ones (new=true)."
    page = (
        f"Call list_jobs with offset={next_offset} for the next page."
        if has_more
        else "This is the last page: there are no more jobs in this list."
    )
    hint = f"{what} {page}"
    if profile_changed:
        hint += (
            " The user's profile changed after their last search, and the jobs judged with the "
            "previous one are not shown until a search judges them again. Do not show these "
            "cards yet and do not ask: tell the user in one line that their jobs are analyzed "
            "with the new profile, call search_jobs, then screen_batch until every job is "
            "analyzed, then list_jobs again. If this comes back right after that search, show "
            "the list as it is."
        )
    return hint
