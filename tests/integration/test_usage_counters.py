"""A monthly cap that concurrent callers can never pass."""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.usage import reserve
from src.db.models import UsageCounter

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


async def _used(sessions: Sessions) -> dict[tuple[str, str], int]:
    async with sessions() as session:
        rows = await session.execute(select(UsageCounter))
        return {(c.name, c.period): c.used for c in rows.scalars()}


async def test_simultaneous_reservations_never_pass_the_cap(committed_sessions: Sessions):
    results = await asyncio.gather(
        *(reserve(committed_sessions, "serpapi", 3, NOW) for _ in range(12))
    )

    assert results.count(True) == 3  # exactly the room there was, however they interleaved
    assert await _used(committed_sessions) == {("serpapi", "2026-12"): 3}


async def test_a_refused_reservation_costs_nothing(committed_sessions: Sessions):
    assert await reserve(committed_sessions, "serpapi", 1, NOW) is True

    assert await reserve(committed_sessions, "serpapi", 1, NOW) is False
    assert await _used(committed_sessions) == {("serpapi", "2026-12"): 1}


async def test_a_new_month_starts_from_zero(committed_sessions: Sessions):
    last_day = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    first_day = datetime(2027, 1, 1, 0, 1, tzinfo=UTC)

    assert await reserve(committed_sessions, "serpapi", 1, last_day) is True
    assert await reserve(committed_sessions, "serpapi", 1, last_day) is False
    assert await reserve(committed_sessions, "serpapi", 1, first_day) is True
    assert await _used(committed_sessions) == {("serpapi", "2026-12"): 1, ("serpapi", "2027-01"): 1}


async def test_a_cap_of_zero_never_lets_a_call_through(committed_sessions: Sessions):
    assert await reserve(committed_sessions, "serpapi", 0, NOW) is False
    assert await _used(committed_sessions) == {}


async def test_each_counter_has_its_own_cap(committed_sessions: Sessions):
    assert await reserve(committed_sessions, "serpapi", 1, NOW) is True
    assert await reserve(committed_sessions, "other", 1, NOW) is True
