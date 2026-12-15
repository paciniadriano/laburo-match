"""The letter the user sent for a job its source no longer lists.

A closed posting is not shown (Get on Board's terms: a job the API stopped returning is removed
within 24 h), but the letter is the user's own text, and they may want to read what they sent
before an interview. So, as the decision lists do with a closed job's title, only the title and
the letter as sent are returned: no checklist (the apply link and declared pay are the
posting's data) and no answers (the questions are the posting's text).
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.decisions.store import get_decision
from src.app.drafting.sent import letter_as_sent
from src.app.jobs.showing import visible_job
from src.db.models import Draft
from src.models.drafting import DraftApplicationResult

_CLOSED_HINT = (
    "Its source no longer lists this job: this is the letter the user sent, kept for them. "
    "Nothing else of the posting can be shown, and the letter can no longer be changed."
)


async def closed_job_letter(
    session: AsyncSession, user_id: UUID, job_id: str
) -> DraftApplicationResult | None:
    """Title and letter as sent of a job the user decided on and has a finished letter for;
    None otherwise (the caller then reports the job as no longer listed)."""
    job = await visible_job(session, user_id, job_id)
    if await get_decision(session, user_id, job.id) is None:
        return None
    draft = await session.scalar(
        select(Draft).where(Draft.user_id == user_id, Draft.job_id == job.id)
    )
    if draft is None or "content" not in draft.content:
        return None
    return DraftApplicationResult(
        job_id=str(job.id),
        title=job.title,
        company="",
        status="done",
        letter=letter_as_sent(draft.content),
        no_longer_listed=True,
        next_step_hint=_CLOSED_HINT,
    )
