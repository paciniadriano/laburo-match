"""Save and read the user's decisions about jobs."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Decision

DecisionStatus = Literal["saved", "discarded", "applied"]


async def upsert_decision(
    session: AsyncSession,
    *,
    user_id: UUID,
    job_id: UUID,
    status: DecisionStatus,
    reason: str,
    eligibility_wrong: bool,
    now: datetime,
) -> Decision:
    """Record the decision, replacing the user's earlier one for this job.

    Status and reason are replaced: the latest decision is the one that counts. The
    `eligibility_wrong` report is kept once made (OR), because it is about the job's verdict,
    not about the decision, so saving or applying later does not take it back.
    """
    statement = insert(Decision).values(
        user_id=user_id,
        job_id=job_id,
        status=status,
        reason=reason,
        eligibility_wrong=eligibility_wrong,
        created_at=now,
        updated_at=now,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["user_id", "job_id"],
        set_={
            "status": statement.excluded.status,
            "reason": statement.excluded.reason,
            "eligibility_wrong": Decision.eligibility_wrong | statement.excluded.eligibility_wrong,
            "updated_at": statement.excluded.updated_at,
        },
    ).returning(Decision)
    result = await session.execute(statement)
    return result.scalar_one()


async def get_decision(session: AsyncSession, user_id: UUID, job_id: UUID) -> Decision | None:
    """The user's decision about one job, if any."""
    return await session.get(Decision, (user_id, job_id))
