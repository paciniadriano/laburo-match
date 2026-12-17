"""`record_decision`: what the user did with one or several jobs (saved, archived or applied).

Read it as the steps of the tool. One call per status: "save the 2 and the 5, archive the
rest" is two calls, never one per job. All or nothing: every job is checked before anything is
written, so an unknown id leaves no decision half recorded. It does not ask the source whether
a job is still listed: the user's record of what they did must not depend on the source
closing the posting.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.decisions.store import upsert_decision
from src.app.jobs.showing import visible_job
from src.config.constants import DECISION_MAX_JOBS
from src.core import clock
from src.core.errors import InvalidInputError, JobNotFoundError
from src.db.models import Job
from src.db.models.decision import REASON_MAX_CHARS
from src.models.decisions import DecidedJob, DecisionStatus, FitWrong, RecordDecisionResult
from src.prompts import next_steps

_HINTS: dict[DecisionStatus, str] = {
    "saved": f"Tell the user the job is saved, and {next_steps.OFFER_LETTER}.",
    "archived": f"Tell the user the job is archived; {next_steps.ARCHIVE_FILTERS}.",
    "applied": "Tell the user the job is recorded as applied.",
}
_MANY_HINTS: dict[DecisionStatus, str] = {
    "saved": (
        "Tell the user which jobs are saved, by title, and offer in one line to write the "
        "letter for any of them."
    ),
    "archived": (
        "Tell the user how many jobs are archived (they can list them and save any of them "
        f"later); {next_steps.ARCHIVE_FILTERS}."
    ),
    "applied": "Tell the user which jobs are recorded as applied, by title.",
}
_WRONG_VERDICT_HINT = " Their report that the verdict is wrong was saved."
_WRONG_FIT_HINT = " Their report that the fit is wrong was saved; it does not change the band."
_COUNT = f"Pass between 1 and {DECISION_MAX_JOBS} job_ids, from the cards."
_ONE_JOB_REPORTS = (
    "eligibility_wrong and fit_wrong report one job: pass only that job's job_id, and record "
    "the others in a call of their own."
)


async def record_decision_tool(
    session: AsyncSession,
    user_id: UUID,
    job_ids: list[str],
    status: DecisionStatus,
    reason: str = "",
    eligibility_wrong: bool = False,
    fit_wrong: FitWrong = "",
) -> RecordDecisionResult:
    # 1. The jobs, each once, in the order given; the reports are about a single job.
    ids = _distinct(job_ids)
    if not 1 <= len(ids) <= DECISION_MAX_JOBS:
        raise InvalidInputError(_COUNT)
    if len(ids) > 1 and (eligibility_wrong or fit_wrong):
        raise InvalidInputError(_ONE_JOB_REPORTS)

    # 2. The reason is a note in the user's words, cut to the length the table keeps.
    reason = reason.strip()[:REASON_MAX_CHARS]

    # 3. Every job must be one the user may see (someone else's pasted job does not exist for
    #    them), before anything is written.
    jobs = [await _visible(session, user_id, job_id) for job_id in ids]

    # 4. Record each, replacing the user's earlier decision about it.
    now = clock.now()
    decisions = [
        await upsert_decision(
            session,
            user_id=user_id,
            job_id=job.id,
            status=status,
            reason=reason,
            eligibility_wrong=eligibility_wrong,
            now=now,
            fit_wrong=fit_wrong,
        )
        for job in jobs
    ]

    # 5. What was stored, and what to tell the user.
    last = decisions[-1]  # with one job, its own; with several, no report was allowed
    return RecordDecisionResult(
        jobs=[DecidedJob(job_id=str(job.id), title=job.title) for job in jobs],
        status=status,
        reason=last.reason,
        eligibility_wrong=last.eligibility_wrong if len(jobs) == 1 else False,
        fit_wrong=last.fit_wrong if len(jobs) == 1 else "",  # type: ignore[arg-type]  # the table's check keeps it valid
        next_step_hint=_hint(status, len(jobs), eligibility_wrong, fit_wrong),
    )


def _distinct(job_ids: list[str]) -> list[str]:
    """The ids stripped, empty ones dropped, each once in its first place."""
    return list(dict.fromkeys(job_id.strip() for job_id in job_ids if job_id.strip()))


async def _visible(session: AsyncSession, user_id: UUID, job_id: str) -> Job:
    """The job, or an error that names which id was wrong among several."""
    try:
        return await visible_job(session, user_id, job_id)
    except JobNotFoundError:
        raise JobNotFoundError(job_id) from None


def _hint(status: DecisionStatus, count: int, eligibility_wrong: bool, fit_wrong: str) -> str:
    hint = _HINTS[status] if count == 1 else _MANY_HINTS[status]
    hint += _WRONG_VERDICT_HINT if eligibility_wrong else ""
    return hint + (_WRONG_FIT_HINT if fit_wrong else "")
