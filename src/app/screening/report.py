"""Turn the state of a run into what `screen_batch` returns: the best jobs judged so far."""

from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.eligibility.result import DISCLAIMER
from src.app.matching.common_gaps import common_gaps
from src.app.screening.listing import open_verdicts
from src.config.constants import AVOIDED_STACK
from src.db.models import RunJob
from src.models.matching import Gap
from src.models.screening import ScreenBatchResult
from src.prompts import next_steps


def _hint(pending: int, failed: int, has_questions: bool, judged_again: int = 0) -> str:
    """What the host does next. While jobs are left, another round at once, saying nothing:
    every job of a search is analyzed in the same reply, since checking them now costs what
    checking them on request would, and "3 jobs not checked yet" told the user nothing they
    could act on (2026-12-16). Then the totals; with questions, no jobs yet: the answers
    change the cards, so showing them first would only show cards about to change.

    Only jobs no call has taken (`pending`) send the host back: jobs another call is still
    processing would make it call again and again, each call finding nothing to take."""
    if pending:
        return (
            f"{pending} jobs of this search are not analyzed yet: call screen_batch again now "
            "with the same run_id, before telling the user anything, until a call says every job "
            "is analyzed (each call is short so that no call is cut)."
        )
    totals = f"Tell the user {next_steps.TOTALS}; {next_steps.SEE_FILTERED}."
    if judged_again:
        # After a profile change a search judges again the jobs the user already has: calling
        # them all new contradicted the one card marked new (Claude Desktop, 2026-12-19).
        totals += (
            f" {judged_again} of the jobs analyzed are not new: they were judged before with the "
            "user's previous profile and now with the current one; say so with the totals, and "
            "never call them new."
        )
    if has_questions:
        then = (
            " Do not show jobs yet. Ask the profile_questions and common_gaps once, numbered; "
            f"{next_steps.WHY_ANSWER}, and that 'ok' skips them. If the user answers: "
            "update_profile; once they confirm, search_jobs and screen_batch again, then "
            "list_jobs. If they skip them or ask to see the jobs: list_jobs."
        )
    else:
        then = " Then call list_jobs to show the jobs."
    lost = f" Tell the user {failed} jobs could not be processed." if failed else ""
    return totals + then + " Every job of this search is analyzed." + lost


async def build_list_result(
    session: AsyncSession, run_id: UUID, list_status: str
) -> ScreenBatchResult:
    """A decision list judged again: how far it is, and the list to show once it is done. No
    totals and no questions: those are a search's, and these jobs are already decided."""
    by_status = await _counts(
        session,
        select(RunJob.status, func.count()).where(RunJob.run_id == run_id),
        RunJob.status,
    )
    pending = by_status.get("pending", 0)
    remaining = pending + by_status.get("processing", 0)
    failed = by_status.get("failed", 0)
    if pending:
        hint = (
            f"{pending} jobs of this list are not analyzed yet: call screen_batch again now with "
            "the same run_id, before telling the user anything."
        )
    else:
        hint = f"The list is analyzed: call list_jobs with status='{list_status}' and show it."
        if failed:
            hint += (
                f" {failed} jobs could not be analyzed and keep their previous verdict: say so "
                "in one line."
            )
    return ScreenBatchResult(
        status="partial" if remaining else "done",
        processed=by_status.get("done", 0),
        failed=failed,
        remaining=remaining,
        next_step_hint=hint,
        disclaimer=DISCLAIMER,
        list_status=list_status,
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
    user_id: UUID,
    current_hash: str,
    asked_before: set[str] | None = None,
    judged_again: int = 0,
) -> ScreenBatchResult:
    """The totals are this search's; the common gaps count over all the user's open jobs
    judged with the profile of `current_hash`, since a question is worth asking for what their
    market asks, not for what one search brought. `asked_before` holds the common gaps earlier
    searches asked, never asked again; `judged_again` counts the search's jobs the user had
    already seen, judged with another profile."""
    # Rows a prefilter already discarded are `done` too, but nobody screened them; a job left
    # out for requiring an avoided technology was screened, and is counted as a discard.
    screened_rows = RunJob.prefilter_reason.in_(("", AVOIDED_STACK))
    open_rows = RunJob.prefilter_reason == ""
    by_status = await _counts(
        session,
        select(RunJob.status, func.count()).where(RunJob.run_id == run_id, screened_rows),
        RunJob.status,
    )
    processed = by_status.get("done", 0)
    failed = by_status.get("failed", 0)
    remaining = by_status.get("pending", 0) + by_status.get("processing", 0)

    totals = await _counts(
        session,
        select(RunJob.eligibility, func.count()).where(
            RunJob.run_id == run_id, RunJob.status == "done", open_rows
        ),
        RunJob.eligibility,
    )
    open_jobs = await open_verdicts(session, user_id, {current_hash})
    gaps = common_gaps(
        ([Gap.model_validate(gap) for gap in run_job.gaps] for run_job in open_jobs),
        asked_before or set(),
    )
    profile_questions = await _profile_questions(session, run_id)
    hint = _hint(by_status.get("pending", 0), failed, bool(gaps or profile_questions), judged_again)
    return ScreenBatchResult(
        status="partial" if remaining else "done",
        processed=processed,
        failed=failed,
        remaining=remaining,
        next_step_hint=hint,
        eligible_total=totals.get("eligible", 0),
        doubtful_total=totals.get("doubtful", 0),
        discarded=await _discarded(session, run_id, totals.get("not_eligible", 0)),
        profile_questions=profile_questions,
        common_gaps=gaps,
        judged_again=judged_again,
        disclaimer=DISCLAIMER,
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


async def _profile_questions(session: AsyncSession, run_id: UUID) -> list[str]:
    rows = await session.scalars(
        select(RunJob.profile_questions)
        .where(RunJob.run_id == run_id, RunJob.status == "done")
        .order_by(RunJob.position)
    )
    return _unique([question for questions in rows for question in questions])
