"""A common gap is asked once per user: a later search, on any day, never asks it again, while
the rounds of one search keep asking the same questions."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.search.runs import gaps_asked_before, record_asked_gaps
from src.db.models import SearchRun, User

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


async def _run(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID:
    run = SearchRun(user_id=user_id, kind="search", expires_at=NOW)
    session.add(run)
    await session.flush()
    return run.id


async def test_what_an_earlier_search_asked_is_asked_before_by_a_later_one(
    session: AsyncSession, user_id: uuid.UUID
):
    monday, tuesday = await _run(session, user_id), await _run(session, user_id)
    await record_asked_gaps(session, monday, ["springboot", "git"])
    await record_asked_gaps(session, monday, ["git", "aws"])  # a later round of the same search

    assert await gaps_asked_before(session, user_id, tuesday) == {"springboot", "git", "aws"}
    # Its own questions are not "before": they stay the same between rounds.
    assert await gaps_asked_before(session, user_id, monday) == set()


async def test_what_one_user_was_asked_never_hides_a_question_from_another(
    session: AsyncSession, user_id: uuid.UUID
):
    other = User(external_id="someone-else")
    session.add(other)
    await session.flush()
    await record_asked_gaps(session, await _run(session, other.id), ["springboot"])

    assert await gaps_asked_before(session, user_id, await _run(session, user_id)) == set()
