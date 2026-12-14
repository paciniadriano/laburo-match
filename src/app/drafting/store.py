"""Save and read the user's application drafts."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Decision, Draft, Job

SENT_LETTER = "sent_letter"  # the letter as the user sent it, in the stored draft


async def ensure_draft(session: AsyncSession, user_id: UUID, job_id: UUID, now: datetime) -> Draft:
    """The user's draft for the job, created empty the first time (one row per user and job)."""
    await session.execute(
        insert(Draft)
        .values(user_id=user_id, job_id=job_id, created_at=now, updated_at=now)
        .on_conflict_do_nothing(index_elements=["user_id", "job_id"])
    )
    draft = await session.scalar(
        select(Draft).where(Draft.user_id == user_id, Draft.job_id == job_id)
    )
    assert draft is not None  # inserted or already there
    return draft


async def read_draft(session: AsyncSession, draft_id: UUID) -> Draft:
    """The row as it is now: read again once the lease is held, since another call may have
    finished the draft meanwhile."""
    draft = await session.get(Draft, draft_id, populate_existing=True)
    assert draft is not None  # drafts are never deleted while their user exists
    return draft


async def approved_drafts(
    session: AsyncSession, user_id: UUID, job_id: UUID, language: str, limit: int
) -> list[tuple[str, dict[str, Any]]]:
    """(posting language, stored draft) of the letters the writer reads as style examples: the
    user's drafts of jobs marked `applied` (other than this one) that went through feedback or
    whose letter they changed by hand and pasted back, the posting's language first, then the
    newest. Only this user's rows, ever.

    A draft sent as written is left out: it shows the model's voice, not the user's, and fed
    back it would copy its own habits from letter to letter. The user's corrections are the
    signal."""
    rows = await session.execute(
        select(Job.language, Draft.content)
        .join(Decision, (Decision.user_id == Draft.user_id) & (Decision.job_id == Draft.job_id))
        .join(Job, Job.id == Draft.job_id)
        .where(
            Draft.user_id == user_id,
            Draft.job_id != job_id,
            Decision.status == "applied",
            or_(Draft.version > 1, Draft.content.has_key(SENT_LETTER)),
            Draft.content.has_key("content"),
        )
        .order_by(Job.language != language, Draft.updated_at.desc())
        .limit(limit)
    )
    return [(language, content) for language, content in rows]


async def sent_letters(
    session: AsyncSession, user_id: UUID, job_id: UUID, limit: int
) -> list[dict[str, Any]]:
    """The stored drafts of the user's latest jobs marked `applied` (other than this one),
    newest decision first: the letters they sent, corrected or not, whose length the next letter
    takes. Unlike style examples, a letter sent as written counts: sending it says its length
    was right."""
    rows = await session.scalars(
        select(Draft.content)
        .join(Decision, (Decision.user_id == Draft.user_id) & (Decision.job_id == Draft.job_id))
        .where(
            Draft.user_id == user_id,
            Draft.job_id != job_id,
            Decision.status == "applied",
            Draft.content.has_key("content"),
        )
        .order_by(Decision.updated_at.desc())
        .limit(limit)
    )
    return list(rows)


async def start_new_version(session: AsyncSession, draft: Draft, now: datetime) -> None:
    """A round of feedback: a new version on a new thread. The finished draft stays in
    `content` until the new one replaces it, as the edit's starting point and as what the
    user keeps if the round fails."""
    draft.version += 1
    draft.status = "in_progress"
    draft.updated_at = now


async def save_finished(
    session: AsyncSession, draft: Draft, content: dict[str, Any], now: datetime
) -> None:
    draft.content = content
    draft.status = "done"
    draft.updated_at = now


async def save_failed(session: AsyncSession, draft: Draft, now: datetime) -> bool:
    """A version that could not be written; its thread is deleted, so the next call starts it
    afresh. With an earlier draft, the user keeps that one (status `done`): True then."""
    kept = bool(draft.content)
    draft.status = "done" if kept else "failed"
    draft.updated_at = now
    return kept
