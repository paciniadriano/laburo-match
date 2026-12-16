"""Decisions: one row per user and job, replaced by the latest one, never shared between users."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.decisions.store import get_decision, upsert_decision
from src.db.models import Decision, Job, User

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


async def _job(session: AsyncSession) -> UUID:
    job = Job(
        source="getonbrd",
        external_id="frontend-1",
        title="Frontend Engineer",
        raw_text="React",
        content_hash="h",
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    session.add(job)
    await session.flush()
    return job.id


async def _record(session: AsyncSession, user_id: UUID, job_id: UUID, **changes) -> Decision:
    arguments = {"status": "saved", "reason": "", "eligibility_wrong": False, "now": NOW}
    arguments |= changes
    return await upsert_decision(session, user_id=user_id, job_id=job_id, **arguments)


async def test_recording_again_replaces_the_decision_in_the_same_row(
    session: AsyncSession, user_id: UUID
):
    job_id = await _job(session)
    later = NOW + timedelta(days=2)

    await _record(session, user_id, job_id, status="discarded", reason="Java only")
    decision = await _record(session, user_id, job_id, status="applied", now=later)

    rows = await session.scalar(select(func.count()).select_from(Decision))
    assert rows == 1
    assert (decision.status, decision.reason) == ("applied", "")
    assert (decision.created_at, decision.updated_at) == (NOW, later)


async def test_the_same_decision_twice_leaves_the_same_row(session: AsyncSession, user_id: UUID):
    # A host that retries the call must not change anything.
    job_id = await _job(session)

    first = await _record(session, user_id, job_id, reason="Good stack")
    second = await _record(session, user_id, job_id, reason="Good stack")

    assert (first.status, first.reason) == (second.status, second.reason) == ("saved", "Good stack")


async def test_a_wrong_verdict_report_is_kept_when_the_user_decides_again(
    session: AsyncSession, user_id: UUID
):
    # The report is about the job's verdict, not the decision: applying later keeps it.
    job_id = await _job(session)

    await _record(session, user_id, job_id, status="discarded", eligibility_wrong=True)
    decision = await _record(session, user_id, job_id, status="applied")

    assert decision.eligibility_wrong is True


async def test_a_wrong_fit_report_is_kept_until_the_user_reports_again(
    session: AsyncSession, user_id: UUID
):
    # Like the verdict report, it is about the job: saving or applying later keeps it, while a
    # new report replaces it, since only the user's latest view of the band counts.
    job_id = await _job(session)

    await _record(session, user_id, job_id, fit_wrong="higher")
    kept = await _record(session, user_id, job_id, status="applied")
    assert kept.fit_wrong == "higher"

    changed = await _record(session, user_id, job_id, fit_wrong="lower")
    assert changed.fit_wrong == "lower"


async def test_each_user_has_their_own_decision_about_a_shared_job(
    session: AsyncSession, user_id: UUID
):
    job_id = await _job(session)
    friend = User(external_id="friend")
    session.add(friend)
    await session.flush()

    await _record(session, user_id, job_id, status="applied")
    await _record(session, friend.id, job_id, status="discarded")

    mine = await get_decision(session, user_id, job_id)
    theirs = await get_decision(session, friend.id, job_id)
    assert (mine and mine.status, theirs and theirs.status) == ("applied", "discarded")
