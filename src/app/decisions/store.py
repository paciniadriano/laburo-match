"""Save and read the user's decisions about jobs."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Decision, Job
from src.models.decisions import DecisionStatus, FitWrong


async def upsert_decision(
    session: AsyncSession,
    *,
    user_id: UUID,
    job_id: UUID,
    status: DecisionStatus,
    reason: str,
    eligibility_wrong: bool,
    now: datetime,
    fit_wrong: FitWrong = "",
) -> Decision:
    """Record the decision, replacing the user's earlier one for this job.

    Status and reason are replaced: the latest decision is the one that counts. The
    `eligibility_wrong` report is kept once made (OR), because it is about the job's verdict,
    not about the decision, so saving or applying later does not take it back. A `fit_wrong`
    report is kept the same way, and a later report replaces it (the user changed their mind).
    """
    statement = insert(Decision).values(
        user_id=user_id,
        job_id=job_id,
        status=status,
        reason=reason,
        eligibility_wrong=eligibility_wrong,
        fit_wrong=fit_wrong,
        created_at=now,
        updated_at=now,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["user_id", "job_id"],
        set_={
            "status": statement.excluded.status,
            "reason": statement.excluded.reason,
            "eligibility_wrong": Decision.eligibility_wrong | statement.excluded.eligibility_wrong,
            "fit_wrong": case(
                (statement.excluded.fit_wrong == "", Decision.fit_wrong),
                else_=statement.excluded.fit_wrong,
            ),
            "updated_at": statement.excluded.updated_at,
        },
    ).returning(Decision)
    # The row RETURNING gives must replace a Decision already loaded in this session, which the
    # ORM would otherwise hand back unchanged.
    result = await session.execute(statement, execution_options={"populate_existing": True})
    return result.scalar_one()


async def get_decision(session: AsyncSession, user_id: UUID, job_id: UUID) -> Decision | None:
    """The user's decision about one job, if any."""
    return await session.get(Decision, (user_id, job_id))


async def decision_counts(session: AsyncSession, user_id: UUID) -> dict[str, int]:
    """How many jobs the user has in each decision status."""
    rows = await session.execute(
        select(Decision.status, func.count())
        .where(Decision.user_id == user_id)
        .group_by(Decision.status)
    )
    return {status: count for status, count in rows.tuples().all()}


async def decided_titles(
    session: AsyncSession, user_id: UUID, statuses: tuple[DecisionStatus, ...]
) -> list[tuple[UUID, str, str, datetime]]:
    """(job_id, title, status, decided_at) of the user's jobs in `statuses`, the latest first.

    Only the title of each job: it may be shown even after its source stopped listing the job.
    """
    rows = await session.execute(
        select(Decision.job_id, Job.title, Decision.status, Decision.updated_at)
        .join(Job, Job.id == Decision.job_id)
        .where(Decision.user_id == user_id, Decision.status.in_(statuses))
        .order_by(Decision.updated_at.desc(), Decision.job_id)
    )
    return list(rows.tuples().all())
