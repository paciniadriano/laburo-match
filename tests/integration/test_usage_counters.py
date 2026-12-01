"""A cap per period that concurrent callers can never pass; the caller names the period."""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.usage import calendar_month, reserve
from src.db.models import UsageCounter

Sessions = async_sessionmaker[AsyncSession]
PERIOD = "2026-12"


async def _used(sessions: Sessions) -> dict[tuple[str, str], int]:
    async with sessions() as session:
        rows = await session.execute(select(UsageCounter))
        return {(c.name, c.period): c.used for c in rows.scalars()}


async def test_simultaneous_reservations_never_pass_the_cap(committed_sessions: Sessions):
    results = await asyncio.gather(
        *(reserve(committed_sessions, "serpapi", 3, PERIOD) for _ in range(12))
    )

    assert results.count(True) == 3  # exactly the room there was, however they interleaved
    assert await _used(committed_sessions) == {("serpapi", "2026-12"): 3}


async def test_a_refused_reservation_costs_nothing(committed_sessions: Sessions):
    assert await reserve(committed_sessions, "serpapi", 1, PERIOD) is True

    assert await reserve(committed_sessions, "serpapi", 1, PERIOD) is False
    assert await _used(committed_sessions) == {("serpapi", "2026-12"): 1}


async def test_a_new_period_starts_from_zero(committed_sessions: Sessions):
    # SerpApi's period is named by its renewal date, not by the calendar month.
    assert await reserve(committed_sessions, "serpapi", 1, "2026-12-18") is True
    assert await reserve(committed_sessions, "serpapi", 1, "2026-12-18") is False
    assert await reserve(committed_sessions, "serpapi", 1, "2027-01-18") is True
    assert await _used(committed_sessions) == {
        ("serpapi", "2026-12-18"): 1,
        ("serpapi", "2027-01-18"): 1,
    }


def test_the_calendar_month_is_taken_in_utc():
    late_in_buenos_aires = datetime(2027, 1, 1, 1, 0, tzinfo=UTC)  # still Dec 31 at UTC-3
    assert calendar_month(late_in_buenos_aires) == "2027-01"
    assert calendar_month(datetime(2026, 12, 31, 23, 59, tzinfo=UTC)) == "2026-12"


async def test_a_cap_of_zero_never_lets_a_call_through(committed_sessions: Sessions):
    assert await reserve(committed_sessions, "serpapi", 0, PERIOD) is False
    assert await _used(committed_sessions) == {}


async def test_each_counter_has_its_own_cap(committed_sessions: Sessions):
    assert await reserve(committed_sessions, "serpapi", 1, PERIOD) is True
    assert await reserve(committed_sessions, "other", 1, PERIOD) is True
