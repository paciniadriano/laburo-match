"""`record_decision`: what the user did with a job (saved, discarded or applied).

Read it as the steps of the tool. It does not ask the source whether the job is still listed:
the user's record of what they did must not depend on the source closing the posting.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.decisions.store import upsert_decision
from src.app.jobs.showing import visible_job
from src.core import clock
from src.db.models.decision import REASON_MAX_CHARS
from src.models.decisions import DecisionStatus, FitWrong, RecordDecisionResult
from src.prompts import next_steps

_HINTS: dict[DecisionStatus, str] = {
    "saved": f"Tell the user the job is saved, and {next_steps.OFFER_LETTER}.",
    "discarded": f"Tell the user the job is discarded; {next_steps.DISCARD_FILTERS}.",
    "applied": "Tell the user the job is recorded as applied.",
}
_WRONG_VERDICT_HINT = " Their report that the verdict is wrong was saved."
_WRONG_FIT_HINT = " Their report that the fit is wrong was saved; it does not change the band."


async def record_decision_tool(
    session: AsyncSession,
    user_id: UUID,
    job_id: str,
    status: DecisionStatus,
    reason: str = "",
    eligibility_wrong: bool = False,
    fit_wrong: FitWrong = "",
) -> RecordDecisionResult:
    # 1. The reason is a note in the user's words, cut to the length the table keeps.
    reason = reason.strip()[:REASON_MAX_CHARS]

    # 2. A job the user may see; someone else's pasted job does not exist for them.
    job = await visible_job(session, user_id, job_id)

    # 3. Record it, replacing the user's earlier decision about this job.
    decision = await upsert_decision(
        session,
        user_id=user_id,
        job_id=job.id,
        status=status,
        reason=reason,
        eligibility_wrong=eligibility_wrong,
        now=clock.now(),
        fit_wrong=fit_wrong,
    )

    # 4. What was stored, and what to tell the user.
    hint = _HINTS[status] + (_WRONG_VERDICT_HINT if eligibility_wrong else "")
    hint += _WRONG_FIT_HINT if fit_wrong else ""
    return RecordDecisionResult(
        job_id=str(job.id),
        title=job.title,
        status=status,
        reason=decision.reason,
        eligibility_wrong=decision.eligibility_wrong,
        fit_wrong=decision.fit_wrong,  # type: ignore[arg-type]  # the table's check keeps it valid
        next_step_hint=hint,
    )
