"""One call at a time per draft: a second call is turned away while the first holds the lease,
and the lease is freed when the holder ends, is cancelled, or dies (it expires)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.drafting.lease import draft_lease, take_lease
from src.app.drafting.store import ensure_draft
from src.db.models import Draft, RunJob
from tests.factories import queue_run

LEASE = 115  # what the settings derive from the default budget and timeout
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
Sessions = async_sessionmaker[AsyncSession]


async def _draft(sessions: Sessions) -> UUID:
    user_id, run_id = await queue_run(sessions, 1)
    async with sessions() as session:
        job_id = await session.scalar(select(RunJob.job_id).where(RunJob.run_id == run_id))
        assert job_id is not None
        draft = await ensure_draft(session, user_id, job_id, NOW)
        await session.commit()
        return draft.id


async def test_while_one_call_works_on_a_draft_another_is_turned_away(
    committed_sessions: Sessions,
):
    draft_id = await _draft(committed_sessions)

    async with draft_lease(committed_sessions, draft_id, NOW, LEASE) as first:
        async with draft_lease(committed_sessions, draft_id, NOW, LEASE) as second:
            assert (first, second) == (True, False)

    async with draft_lease(committed_sessions, draft_id, NOW, LEASE) as after:
        assert after  # freed when the first call ended


async def test_a_call_cut_through_an_anyio_scope_frees_the_draft(committed_sessions: Sessions):
    # FastMCP cancels this way: every await in the cut scope raises again, so the release must
    # be shielded to run at all (`Task.cancel()` would pass without the shield).
    draft_id = await _draft(committed_sessions)

    with anyio.move_on_after(0.2) as cut:
        async with draft_lease(committed_sessions, draft_id, NOW, LEASE) as held:
            assert held
            await anyio.sleep(10)  # the workflow, cut by the deadline
    assert cut.cancelled_caught

    async with draft_lease(committed_sessions, draft_id, NOW, LEASE) as next_call:
        assert next_call


async def test_the_lease_of_a_call_that_died_expires_and_the_next_call_takes_it(
    committed_sessions: Sessions,
):
    draft_id = await _draft(committed_sessions)
    async with committed_sessions() as session:  # taken and never freed: the process died
        assert await take_lease(session, draft_id, NOW, LEASE)
        await session.commit()

    soon = NOW + timedelta(seconds=LEASE - 1)
    later = NOW + timedelta(seconds=LEASE + 1)
    async with draft_lease(committed_sessions, draft_id, soon, LEASE) as before_expiry:
        assert not before_expiry  # it could still be a live call
    async with draft_lease(committed_sessions, draft_id, later, LEASE) as after_expiry:
        assert after_expiry


async def test_a_user_has_one_draft_per_job(committed_sessions: Sessions):
    draft_id = await _draft(committed_sessions)
    async with committed_sessions() as session:
        draft = await session.get_one(Draft, draft_id)
        again = await ensure_draft(session, draft.user_id, draft.job_id, NOW)
        rows = await session.scalar(select(func.count()).select_from(Draft))

    assert (again.id, rows) == (draft_id, 1)
