"""`list_jobs`: one page of the jobs the user already has a verdict for, or decided on.

Read it as the steps of the tool. It never screens a job itself: in `to_review` and `filtered`
a verdict computed with another profile is left out, the hint says when the profile changed
after the last search, and the next search judges again what it still brings; a decision list
with such verdicts hands the host a run of those jobs to analyze before it is shown, and a job
its source closed keeps its old verdict behind its title. It only confirms with their source the
jobs that must be confirmed to be shown (Get on Board, daily).

A page starts after the last card of the one before (the `after` cursor it returned), so
deciding on cards never skips a job. In the list to review, the hint ends every page with the
one question that decides it ("Which ones do you save? I archive the rest…"), so seen jobs stop
coming back without the user paging by hand.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.decisions.store import decision_counts
from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.freshness import unseen_cutoffs
from src.app.profile.store import load_judging_profile
from src.app.screening.cursor import decode
from src.app.screening.list_refresh import run_to_judge_list
from src.app.screening.listing import JudgedPage, list_decided_jobs, list_judged_jobs
from src.app.screening.screening_hash import screening_hash
from src.app.search.fetch import refresh_before_showing
from src.app.search.plan import source_query
from src.config.constants import LIST_JOBS_DEFAULT_LIMIT, LIST_JOBS_MAX_LIMIT
from src.config.settings import Settings
from src.core import clock
from src.models.listing import ListJobsResult, ListStatus
from src.prompts import next_steps
from src.sources.base import JobSource


async def list_jobs_tool(
    session: AsyncSession,
    sources: list[JobSource],
    settings: Settings,
    user_id: UUID,
    status: ListStatus = "to_review",
    limit: int = LIST_JOBS_DEFAULT_LIMIT,
    after: str = "",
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

    # 3. A decision list asked for is judged with today's profile first: when some of its jobs
    #    were judged with another one, the host analyzes them and lists again.
    cutoffs = unseen_cutoffs(sources, now)
    if status in ("saved", "applied", "archived"):
        run_id = await run_to_judge_list(
            session, user_id, status, current_hash, cutoffs, now, settings.claim_stale_seconds
        )
        if run_id is not None:
            return _judge_first(status, run_id)

    # 4. Read one page after the last card shown, within the size the host's context can take.
    limit = max(1, min(limit, LIST_JOBS_MAX_LIMIT))
    cursor = decode(after)
    page: JudgedPage
    if status in ("to_review", "filtered"):
        page = await list_judged_jobs(
            session,
            user_id,
            status,
            limit,
            cursor,
            current_hash,
            now,
            target_roles,
            cutoffs,
            judging.exclusions.max_job_age_days or settings.job_max_age_days,
        )
    else:
        page = await list_decided_jobs(
            session, user_id, status, limit, cursor, current_hash, cutoffs, target_roles
        )

    # 5. Say whether there is more, and what the host should do with it.
    counts = await decision_counts(session, user_id)
    hint = _hint(status, page, counts)
    return ListJobsResult(
        status=status,
        items=page.items,
        total=page.total,
        new_total=page.new_total,
        first_number=page.first_number,
        has_more=bool(page.next_after),
        next_after=page.next_after,
        next_step_hint=hint + _not_listed(page.no_longer_listed, warnings),
        disclaimer=DISCLAIMER,
    )


def _judge_first(status: ListStatus, run_id: UUID) -> ListJobsResult:
    hint = (
        "Some jobs of this list were judged with the user's previous profile. Do not show "
        "cards yet and do not ask: tell the user in one line that they are analyzed with their "
        f"current profile, call screen_batch with run_id='{run_id}' until every job is "
        f"analyzed, then list_jobs with status='{status}' again."
    )
    return ListJobsResult(
        status=status,
        items=[],
        total=0,
        first_number=1,
        has_more=False,
        next_after="",
        next_step_hint=hint,
        disclaimer=DISCLAIMER,
        run_id=str(run_id),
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
    "Show every card, numbered from first_number: title, company, source, whether they may "
    "apply with its quote, fit band and fit_summary, badges, and the link to the full posting, "
    "where they also apply (apply_url), on its own line, its text naming the action and the "
    "site it goes to (apply_site): 'See and apply on jobleads.com', in their language, never "
    "the site alone. When a card looks like a copy of one you showed (the same company or "
    "description, another site), say so next to it as your own reading ('looks like a copy "
    "of 2'), never hiding or skipping it. Use the job_id of each one. Once per conversation, "
    f"after the cards, add one line: {next_steps.FIT_FROM_CV}."
)
_DECIDED = (
    " A card with no_longer_listed=true is a job its source closed: show only its title and "
    "say the source no longer lists it."
)
_DECIDED_ORDER = "most useful first, as in the list to review."
_WHAT: dict[ListStatus, str] = {
    "to_review": _CARDS,
    "filtered": (
        "These jobs were left out automatically; each reason says why. If the user says a "
        "verdict is wrong, record their decision with eligibility_wrong=true."
    ),
    "saved": f"The jobs the user saved, {_DECIDED_ORDER} {_CARDS}{_DECIDED}",
    "applied": f"The jobs the user applied to, {_DECIDED_ORDER} {_CARDS}{_DECIDED}",
    "archived": (
        f"The jobs the user archived, {_DECIDED_ORDER} {_CARDS}{_DECIDED} To bring one back, "
        "save it (record_decision with status 'saved')."
    ),
}


def _hint(status: ListStatus, page: JudgedPage, counts: dict[str, int]) -> str:
    what = _WHAT[status]
    if page.new_total:
        what += f" {page.new_total} are new since the searches before: say which ones (new=true)."
    hint = f"{what} {_next(status, page, counts)}"
    if page.profile_changed:
        hint += (
            " The user's profile changed after their last search, and the jobs judged with the "
            "previous one are not shown until a search judges them again. Do not show these "
            "cards yet and do not ask: tell the user in one line that their jobs are analyzed "
            "with the new profile, call search_jobs, then screen_batch until every job is "
            "analyzed, then list_jobs again. If this comes back right after that search, show "
            "the list as it is."
        )
    return hint


def _next(status: ListStatus, page: JudgedPage, counts: dict[str, int]) -> str:
    """What comes after the cards: in the list to review, the one question that decides the
    page and moves on; elsewhere, the next page or the end."""
    more = f"list_jobs with after='{page.next_after}'"
    if status == "to_review" and page.items:
        ask = (
            "Then ask in one line: 'Which ones do you save? I archive the rest"
            + (" and show you the next ones" if page.next_after else "")
            + ". Archived jobs can be listed and saved whenever you want.' Show only this "
            "page, then STOP until they answer: the next page comes after their answer, never "
            "in the same message. Archive the rest only when the user says which ones they save "
            "(a question about a card is not a decision): record_decision once with the saved "
            "job_ids and once as 'archived' with every other card you showed since they last "
            "decided (every page shown since then, not only this one)"
        )
        if page.next_after:
            return f"{ask}, then {more}. If they ask for more without deciding, {more}."
        return f"{ask}. This is the end of the list: {_end(counts)}"
    if page.next_after:
        return f"For the next page, {more} (the numbers go on)."
    if status == "to_review":
        return f"There are no jobs to review: {_end(counts)}"
    return "This is the last page: there are no more jobs in this list."


def _end(counts: dict[str, int]) -> str:
    saved, archived = counts.get("saved", 0), counts.get("archived", 0)
    return (
        f"say there are no more jobs to review, and that they have {saved} saved and "
        f"{archived} archived (list_jobs with that status shows them)."
    )
