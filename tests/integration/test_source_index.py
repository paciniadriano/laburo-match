"""The query index: a source with `refresh_days` is asked at most that often per request key,
and the jobs it found are served from the database in between, to every user."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.settings import Settings
from src.core import clock
from src.db.models import Profile, RunJob, SourceRequest, SourceRequestJob, User
from src.sources.base import EMPTY_DUE, SourceQuery, SourceResult
from src.tools.search_jobs import search_jobs_tool
from tests.factories import make_source_job
from tests.fakes.fake_source import FakeSource, IndexedFakeSource

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)


def _jobs(*ids: str) -> list:
    return [make_source_job(job_id, posted_at=NOW - timedelta(days=1)) for job_id in ids]


async def _search(session: AsyncSession, user_id: UUID, source, at: datetime = NOW):
    with clock.freeze(at):
        return await search_jobs_tool(session, [source], SETTINGS, user_id)


async def test_the_first_search_asks_every_key_and_remembers_what_each_one_found(
    session: AsyncSession, user_id: UUID
):
    source = IndexedFakeSource({"frontend|ar": _jobs("a", "b"), "react|ar": _jobs("b", "c")})

    summary = await _search(session, user_id, source)

    assert source.calls == [{"frontend|ar": None, "react|ar": None}]
    assert summary.fetched == 3
    requests = (await session.scalars(select(SourceRequest))).all()
    assert sorted((r.request_key, r.state, r.last_fetched_at) for r in requests) == [
        ("frontend|ar", {"fetches": 1}, NOW),
        ("react|ar", {"fetches": 1}, NOW),
    ]
    assert await session.scalar(select(func.count()).select_from(SourceRequestJob)) == 4


async def test_within_refresh_days_nothing_is_asked_and_the_jobs_come_from_the_index(
    session: AsyncSession, user_id: UUID
):
    source = IndexedFakeSource({"frontend|ar": _jobs("a", "b")})
    await _search(session, user_id, source)
    await session.execute(update(RunJob).values(status="done"))  # as if screen_batch judged them

    summary = await _search(session, user_id, source, NOW + timedelta(days=6, hours=23))

    assert len(source.calls) == 1  # the second search spent nothing
    assert (summary.fetched, summary.already_seen) == (2, 2)
    assert summary.by_source == {"getonbrd": 2}


async def test_after_refresh_days_the_key_is_asked_again_with_its_previous_state(
    session: AsyncSession, user_id: UUID
):
    source = IndexedFakeSource({"frontend|ar": _jobs("a")})
    await _search(session, user_id, source)
    source.jobs_by_key["frontend|ar"] = _jobs("new")  # an incremental answer: only what is new

    summary = await _search(session, user_id, source, NOW + timedelta(days=7))

    assert source.calls[1] == {"frontend|ar": {"fetches": 1}}
    request = await session.scalar(select(SourceRequest))
    assert request is not None and request.state == {"fetches": 2}
    assert summary.fetched == 2  # the new job plus the one the index already knew


async def test_a_key_that_failed_is_not_marked_fresh_and_is_asked_again_next_time(
    session: AsyncSession, user_id: UUID
):
    source = IndexedFakeSource(
        {"frontend|ar": _jobs("a"), "react|ar": _jobs("b")}, failing=frozenset({"react|ar"})
    )
    summary = await _search(session, user_id, source)
    assert summary.warnings == ["Get on Board: react|ar failed."]

    await _search(session, user_id, source, NOW + timedelta(hours=1))

    assert source.calls[1] == {"react|ar": None}


async def _another_user(session: AsyncSession) -> UUID:
    other = User(external_id="friend")
    session.add(other)
    await session.flush()
    preferences = {"target_roles": ["Frontend Engineer"]}
    session.add(Profile(user_id=other.id, is_complete=True, preferences=preferences))
    await session.flush()
    return other.id


async def test_the_index_is_shared_so_another_user_gets_the_jobs_without_a_new_request(
    session: AsyncSession, user_id: UUID
):
    source = IndexedFakeSource({"frontend|ar": _jobs("a", "b")})
    await _search(session, user_id, source)

    friend = await _another_user(session)
    summary = await _search(session, friend, source, NOW + timedelta(hours=1))

    assert len(source.calls) == 1
    assert (summary.fetched, summary.to_screen) == (2, 2)


async def test_a_job_its_source_stopped_returning_never_comes_back_from_the_index(
    session: AsyncSession, user_id: UUID
):
    # Get on Board's shape: asked daily, and its jobs are shown only while confirmed (24 h).
    source = IndexedFakeSource(
        {"programming": _jobs("a", "b")}, refresh_days=1, max_unseen_hours=24
    )
    await _search(session, user_id, source)
    source.jobs_by_key["programming"] = _jobs("a")  # "b" was taken down
    asked = await _search(session, user_id, source, NOW + timedelta(hours=30))

    friend = await _another_user(session)
    from_index = await _search(session, friend, source, NOW + timedelta(hours=31))

    assert len(source.calls) == 2  # the friend's search was answered by the index...
    assert asked.fetched == 1
    assert from_index.fetched == 1  # ...which still links "b", but it was not confirmed


async def test_a_source_without_refresh_days_never_touches_the_index(
    session: AsyncSession, user_id: UUID
):
    source = FakeSource(_jobs("a"))
    await _search(session, user_id, source)
    await _search(session, user_id, source, NOW + timedelta(minutes=5))

    assert len(source.queries) == 2  # asked every time, as always
    assert await session.scalar(select(func.count()).select_from(SourceRequest)) == 0


async def test_a_due_key_that_fails_still_shows_the_jobs_it_found_before(
    session: AsyncSession, user_id: UUID
):
    source = IndexedFakeSource({"frontend|ar": _jobs("a", "b")})
    await _search(session, user_id, source)
    await session.execute(update(RunJob).values(status="done"))
    source.failing = frozenset({"frontend|ar"})

    summary = await _search(session, user_id, source, NOW + timedelta(days=7))

    assert source.calls[1] == {"frontend|ar": {"fetches": 1}}
    assert summary.fetched == 2  # a timeout does not lose what the index knew
    request = await session.scalar(select(SourceRequest))
    assert request is not None and request.last_fetched_at == NOW  # still due next time


class _NoMarketSource(IndexedFakeSource):
    """An indexed source with no request for this query (no market for the person's country)."""

    def request_keys(self, query: SourceQuery) -> list[str]:
        return []

    async def fetch(self, query: SourceQuery, due=EMPTY_DUE) -> SourceResult:  # noqa: ANN001
        self.calls.append(dict(due))
        return SourceResult([], ["is not available for your country yet."])


async def test_an_indexed_source_with_no_requests_is_still_asked_so_it_can_say_why(
    session: AsyncSession, user_id: UUID
):
    source = _NoMarketSource({})

    summary = await _search(session, user_id, source)

    assert source.calls == [{}]
    assert summary.warnings == ["Get on Board: is not available for your country yet."]


class _KeyPerRole(IndexedFakeSource):
    """A source asked once per role, as Google Jobs is."""

    def request_keys(self, query: SourceQuery) -> list[str]:
        return [f"{role.lower()}|ar" for role in query.target_roles]


def _google_jobs() -> _KeyPerRole:
    # The seeded profile searches "Frontend Engineer" and "Full-Stack Developer".
    jobs = {"frontend engineer|ar": _jobs("f"), "full-stack developer|ar": _jobs("s")}
    return _KeyPerRole(jobs, refresh_days=6, name="google_jobs")


async def _search_both(session: AsyncSession, user_id: UUID, sources: list, at: datetime):
    with clock.freeze(at):
        return await search_jobs_tool(session, sources, SETTINGS, user_id)


async def test_a_search_names_the_roles_a_slower_source_was_not_asked_for_and_when_it_will_be(
    session: AsyncSession, user_id: UUID
):
    google, daily = _google_jobs(), IndexedFakeSource({"programming": _jobs("g")}, refresh_days=1)
    first = await _search_both(session, user_id, [google, daily], NOW)
    assert first.source_notes == []  # every role was asked: nothing to explain

    later = await _search_both(session, user_id, [google, daily], NOW + timedelta(days=2))

    assert later.source_notes == [
        "Google Jobs is asked once every 6 days per role, since few of its postings change "
        "from one day to the next (Get on Board: every day). Not asked in this search: "
        "Frontend Engineer (last asked 24 Nov, next from 30 Nov), Full-Stack Developer (last "
        "asked 24 Nov, next from 30 Nov). The jobs found then are included."
    ]


async def test_a_role_asked_in_this_search_is_not_named(session: AsyncSession, user_id: UUID):
    google = _google_jobs()
    await _search_both(session, user_id, [google], NOW)
    await session.execute(  # the Full-Stack request falls due, as a role added later would be
        update(SourceRequest)
        .where(SourceRequest.request_key == "full-stack developer|ar")
        .values(last_fetched_at=NOW - timedelta(days=6))
    )

    later = await _search_both(session, user_id, [google], NOW + timedelta(days=1))

    assert google.calls[-1] == {"full-stack developer|ar": {"fetches": 1}}
    [note] = later.source_notes
    assert (
        "Not asked in this search: Frontend Engineer (last asked 24 Nov, next from 30 Nov)." in note
    )
    assert "Full-Stack" not in note and "every day" not in note  # no daily source to compare
