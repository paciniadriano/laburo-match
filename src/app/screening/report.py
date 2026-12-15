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


def _hint(remaining: int, failed: int, has_questions: bool) -> str:
    """What the host does next. With questions, no jobs yet: the answers change the cards, so
    showing them first would only show cards about to change."""
    totals = (
        "Tell the user the totals: eligible, doubtful and discarded by reason; "
        f"{next_steps.SEE_FILTERED}."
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
    more = (
        f" {remaining} jobs are not checked yet: offer to check more, and call screen_batch "
        "again with the same run_id only if the user wants it."
        if remaining
        else " Every job of this search is checked."
    )
    lost = f" Tell the user {failed} jobs could not be processed." if failed else ""
    return totals + then + more + lost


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
    source_warnings: tuple[str, ...] | list[str] = (),
    asked_before: set[str] | None = None,
) -> ScreenBatchResult:
    """The totals are this search's; the common gaps count over all the user's open jobs
    judged with the profile of `current_hash`, since a question is worth asking for what their
    market asks, not for what one search brought. `asked_before` holds the common gaps earlier
    searches asked, never asked again."""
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
    open_jobs = await open_verdicts(session, user_id, current_hash)
    gaps = common_gaps(
        ([Gap.model_validate(gap) for gap in run_job.gaps] for run_job in open_jobs),
        asked_before or set(),
    )
    profile_questions = await _profile_questions(session, run_id)
    hint = _hint(remaining, failed, bool(gaps or profile_questions))
    if source_warnings:  # the jobs it could not confirm will not be shown
        hint += (
            f" Some jobs could not be confirmed with their source: {'; '.join(source_warnings)}."
        )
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
