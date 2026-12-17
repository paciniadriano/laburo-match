"""`record_decision`: who may record a decision about which job, and what the host is told."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.constants import DECISION_MAX_JOBS
from src.core import clock
from src.core.errors import InvalidInputError, JobNotFoundError
from src.db.models import Decision, Job, User
from src.tools.record_decision import record_decision_tool

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


async def _job(session: AsyncSession, **columns) -> Job:
    fields = {
        "source": "getonbrd",
        "external_id": "frontend-1",
        "last_seen_at": NOW,
        "title": "Frontend Engineer",
    }
    fields |= columns
    job = Job(raw_text="React", content_hash="h", first_seen_at=NOW, **fields)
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
        await record_decision_tool(session, user_id, [str(pasted.id)], "saved")

    assert await session.scalar(select(func.count()).select_from(Decision)) == 0


async def test_a_job_the_source_no_longer_lists_can_still_be_recorded(
    session: AsyncSession, user_id: UUID
):
    # The user applied before Get on Board closed the posting: their record must not depend on it.
    closed = await _job(session, last_seen_at=NOW - timedelta(days=5))

    with clock.freeze(NOW):
        result = await record_decision_tool(session, user_id, [str(closed.id)], "applied")

    assert (result.status, result.jobs[0].title) == ("applied", "Frontend Engineer")


async def test_archiving_keeps_the_reason_and_hints_at_excluding_the_company(
    session: AsyncSession, user_id: UUID
):
    job = await _job(session)

    with clock.freeze(NOW):
        result = await record_decision_tool(
            session, user_id, [str(job.id)], "archived", "  " + "x" * 600, eligibility_wrong=True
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
            session, user_id, [str(job.id)], "saved", fit_wrong="higher"
        )

    assert result.fit_wrong == "higher"
    assert "fit is wrong was saved; it does not change the band" in result.next_step_hint
    assert "verdict is wrong" not in result.next_step_hint


async def _decisions(session: AsyncSession) -> dict[UUID, str]:
    rows = await session.execute(select(Decision.job_id, Decision.status))
    return dict(rows.tuples().all())


async def test_several_jobs_are_decided_in_one_call_each_once_in_the_order_given(
    session: AsyncSession, user_id: UUID
):
    first = await _job(session, external_id="a", title="First")
    second = await _job(session, external_id="b", title="Second")

    with clock.freeze(NOW):
        result = await record_decision_tool(
            session, user_id, [str(second.id), f" {first.id} ", str(second.id)], "archived"
        )

    assert [job.title for job in result.jobs] == ["Second", "First"]
    assert await _decisions(session) == {first.id: "archived", second.id: "archived"}
    assert "how many jobs are archived" in result.next_step_hint


async def test_one_unknown_job_records_nothing_and_the_error_names_it(
    session: AsyncSession, user_id: UUID
):
    friend = User(external_id="friend")
    session.add(friend)
    await session.flush()
    mine = await _job(session)
    theirs = await _job(session, source="pasted", owner_user_id=friend.id)

    with pytest.raises(JobNotFoundError, match=str(theirs.id)), clock.freeze(NOW):
        await record_decision_tool(session, user_id, [str(mine.id), str(theirs.id)], "saved")

    assert await _decisions(session) == {}


@pytest.mark.parametrize("report", [{"eligibility_wrong": True}, {"fit_wrong": "lower"}])
async def test_a_report_about_a_verdict_or_a_fit_names_one_job(
    session: AsyncSession, user_id: UUID, report: dict
):
    first = await _job(session, external_id="a")
    second = await _job(session, external_id="b")

    with pytest.raises(InvalidInputError, match="one job"), clock.freeze(NOW):
        await record_decision_tool(
            session, user_id, [str(first.id), str(second.id)], "saved", **report
        )

    assert await _decisions(session) == {}


@pytest.mark.parametrize("count", [0, DECISION_MAX_JOBS + 1])
async def test_a_call_decides_on_at_least_one_job_and_at_most_a_bound(
    session: AsyncSession, user_id: UUID, count: int
):
    ids = [str(uuid4()) for _ in range(count)] or ["  "]

    with pytest.raises(InvalidInputError, match="between 1 and"), clock.freeze(NOW):
        await record_decision_tool(session, user_id, ids, "saved")
