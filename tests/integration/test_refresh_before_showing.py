"""Get on Board's terms: what is shown is confirmed within 24 hours. Tools that show jobs ask the
source's due requests first, and a job it does not confirm is not shown."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import event, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.config.settings import Settings
from src.core import clock
from src.db.models import Job
from src.llm import use_backend
from src.tools.list_jobs import list_jobs_tool
from src.tools.screen_batch import screen_batch_tool
from tests.factories import make_source_job, queue_run
from tests.fakes.fake_source import IndexedFakeSource
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)  # when `queue_run` stores the jobs
TWO_DAYS_LATER = NOW + timedelta(days=2)
SETTINGS = Settings.from_env_file(None)

Sessions = async_sessionmaker[AsyncSession]


def _getonbrd(*titles: str, failing: bool = False) -> IndexedFakeSource:
    """Asked daily; lists the jobs of `queue_run` with these titles ("Role 0" is `job-0`)."""
    jobs = [
        make_source_job(f"job-{title.split()[-1]}", title=title, **LATAM_BODY) for title in titles
    ]
    return IndexedFakeSource(
        {"programming": jobs},
        refresh_days=1,
        max_unseen_hours=24,
        failing=frozenset({"programming"}) if failing else frozenset(),
    )


async def _screened_run(sessions: Sessions, jobs: int) -> tuple[UUID, UUID]:
    user_id, run_id = await queue_run(sessions, jobs, lambda n: LATAM_BODY)
    with use_backend(LatamLLM()), clock.freeze(NOW):
        await screen_batch_tool(sessions, SETTINGS, user_id, str(run_id))
    return user_id, run_id


async def _list(sessions: Sessions, user_id: UUID, source: IndexedFakeSource, at: datetime):
    async with sessions() as session:
        with clock.freeze(at):
            result = await list_jobs_tool(session, [source], SETTINGS, user_id)
        await session.commit()
        return result


async def test_two_days_later_the_list_shows_only_what_the_source_still_lists(
    committed_sessions: Sessions,
):
    user_id, _ = await _screened_run(committed_sessions, 2)
    source = _getonbrd("Role 0")  # "Role 1" was taken down

    result = await _list(committed_sessions, user_id, source, TWO_DAYS_LATER)

    assert source.calls == [{"programming": None}]  # asked before showing anything
    assert [item.title for item in result.items] == ["Role 0"]
    assert "1 jobs are not shown because their source no longer lists them" in (
        result.next_step_hint
    )


async def test_once_confirmed_the_source_is_not_asked_again_that_day(
    committed_sessions: Sessions,
):
    user_id, _ = await _screened_run(committed_sessions, 1)
    source = _getonbrd("Role 0")

    await _list(committed_sessions, user_id, source, TWO_DAYS_LATER)
    again = await _list(committed_sessions, user_id, source, TWO_DAYS_LATER + timedelta(hours=3))

    assert len(source.calls) == 1  # one refresh serves every read (and every user) that day
    assert [item.title for item in again.items] == ["Role 0"]


async def test_jobs_the_source_could_not_confirm_are_hidden_and_the_hint_says_why(
    committed_sessions: Sessions,
):
    user_id, _ = await _screened_run(committed_sessions, 1)

    result = await _list(committed_sessions, user_id, _getonbrd(failing=True), TWO_DAYS_LATER)

    assert result.items == []
    assert "could not confirm them (Get on Board: programming failed.)" in result.next_step_hint


async def test_a_failed_refresh_hides_nothing_confirmed_within_the_day(
    committed_sessions: Sessions,
):
    user_id, _ = await _screened_run(committed_sessions, 1)

    result = await _list(
        committed_sessions, user_id, _getonbrd(failing=True), NOW + timedelta(hours=3)
    )

    assert [item.title for item in result.items] == ["Role 0"]


async def test_a_run_continued_later_shows_no_card_the_source_took_down(
    committed_sessions: Sessions,
):
    user_id, run_id = await _screened_run(committed_sessions, 2)
    # The search took these from the index, last confirmed the evening before.
    async with committed_sessions() as session:
        await session.execute(update(Job).values(last_seen_at=NOW - timedelta(hours=10)))
        await session.commit()

    # A round asks no source (it shows no job); the list confirms before it shows.
    with use_backend(LatamLLM()), clock.freeze(NOW + timedelta(hours=20)):  # the run is alive
        await screen_batch_tool(committed_sessions, SETTINGS, user_id, str(run_id))
    result = await _list(
        committed_sessions, user_id, _getonbrd("Role 0"), NOW + timedelta(hours=20)
    )

    assert [card.title for card in result.items] == ["Role 0"]


class ConnectionCountingSource(IndexedFakeSource):
    """Records how many database connections are taken while it answers."""

    def __init__(self, engine: AsyncEngine, source: IndexedFakeSource) -> None:
        super().__init__(
            source.jobs_by_key, refresh_days=1, max_unseen_hours=24, failing=source.failing
        )
        self.taken = 0
        self.taken_while_answering: list[int] = []
        event.listen(engine.sync_engine, "checkout", lambda *_: self._count(+1))
        event.listen(engine.sync_engine, "checkin", lambda *_: self._count(-1))

    def _count(self, change: int) -> None:
        self.taken += change

    async def fetch(self, *args, **kwargs):  # type: ignore[override]
        self.taken_while_answering.append(self.taken)
        return await super().fetch(*args, **kwargs)


async def test_no_connection_is_held_while_a_source_answers(
    committed_sessions: Sessions, engine: AsyncEngine
):
    """A source can take seconds (a rate limit, a slow page); a connection held meanwhile is
    one fewer for every other user of a fixed pool."""
    user_id, _ = await _screened_run(committed_sessions, 1)
    source = ConnectionCountingSource(engine, _getonbrd("Role 0"))

    result = await _list(committed_sessions, user_id, source, TWO_DAYS_LATER)

    assert source.taken_while_answering == [0]
    assert [card.title for card in result.items] == ["Role 0"]  # and it still listed the job
