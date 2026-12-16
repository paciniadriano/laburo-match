"""`record_decision`: who may record a decision about which job, and what the host is told."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import clock
from src.core.errors import JobNotFoundError
from src.db.models import Decision, Job, User
from src.tools.record_decision import record_decision_tool

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


async def _job(session: AsyncSession, **columns) -> Job:
    fields = {"source": "getonbrd", "external_id": "frontend-1", "last_seen_at": NOW}
    fields |= columns
    job = Job(
        title="Frontend Engineer", raw_text="React", content_hash="h", first_seen_at=NOW, **fields
    )
    session.add(job)
    await session.flush()
    return job


async def test_a_job_another_user_pasted_does_not_exist_for_the_caller(
    session: AsyncSession, user_id: UUID
):
    friend = User(external_id="friend")
    session.add(friend)
    await session.flush()
    pasted = await _job(session, source="pasted", owner_user_id=friend.id)

    with pytest.raises(JobNotFoundError), clock.freeze(NOW):
        await record_decision_tool(session, user_id, str(pasted.id), "saved")

    assert await session.scalar(select(func.count()).select_from(Decision)) == 0


async def test_a_job_the_source_no_longer_lists_can_still_be_recorded(
    session: AsyncSession, user_id: UUID
):
    # The user applied before Get on Board closed the posting: their record must not depend on it.
    closed = await _job(session, last_seen_at=NOW - timedelta(days=5))

    with clock.freeze(NOW):
        result = await record_decision_tool(session, user_id, str(closed.id), "applied")

    assert (result.status, result.title) == ("applied", "Frontend Engineer")


async def test_a_discard_keeps_the_reason_and_hints_at_excluding_the_company(
    session: AsyncSession, user_id: UUID
):
    job = await _job(session)

    with clock.freeze(NOW):
        result = await record_decision_tool(
            session, user_id, str(job.id), "discarded", "  " + "x" * 600, eligibility_wrong=True
        )

    assert result.reason == "x" * 500  # a note, cut to what the table keeps
    assert "update_profile" in result.next_step_hint
    assert "verdict is wrong was saved" in result.next_step_hint
    assert result.eligibility_wrong is True


async def test_a_wrong_fit_report_is_stored_and_the_host_told_the_band_stays(
    session: AsyncSession, user_id: UUID
):
    job = await _job(session)

    with clock.freeze(NOW):
        result = await record_decision_tool(
            session, user_id, str(job.id), "saved", fit_wrong="higher"
        )

    assert result.fit_wrong == "higher"
    assert "fit is wrong was saved; it does not change the band" in result.next_step_hint
    assert "verdict is wrong" not in result.next_step_hint
