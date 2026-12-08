"""Save and read the user's application drafts."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Draft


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
