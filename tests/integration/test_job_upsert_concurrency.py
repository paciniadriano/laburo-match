"""Several users refresh the same shared jobs at once: their upserts must never deadlock."""

import asyncio
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.jobs.store import upsert_shared_jobs
from tests.factories import make_source_job

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


async def test_two_upserts_of_the_same_jobs_in_opposite_orders_never_deadlock(
    committed_sessions: async_sessionmaker[AsyncSession],
):
    a, b = make_source_job("a"), make_source_job("b")
    async with committed_sessions() as setup:  # both rows exist, so each upsert locks them
        await upsert_shared_jobs(setup, [a, b], NOW)
        await setup.commit()

    async with committed_sessions() as first, committed_sessions() as second:
        await upsert_shared_jobs(first, [a], NOW)  # the first holds "a"

        async def second_search() -> None:  # given "b" first: unsorted, it would lock "b"
            await upsert_shared_jobs(second, [b, a], NOW)
            await second.commit()

        waiting = asyncio.create_task(second_search())
        await asyncio.sleep(0.3)  # time for the second to queue behind "a"
        # Without a fixed lock order the second holds "b" and waits for "a" while the first
        # waits for "b": Postgres would abort one of them with a deadlock error.
        await upsert_shared_jobs(first, [b], NOW)
        await first.commit()
        await waiting
