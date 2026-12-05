"""A screening round: a pool of workers, most relevant jobs first, bounded by time."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import anyio
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import load_judging_profile
from src.app.screening import screen as screen_module
from src.app.screening.extract_batch import extract_one
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screen import ScreenStats
from src.db.models import Job, RunJob
from src.db.session import make_server_engine, make_session_factory
from src.llm import use_backend
from tests.factories import queue_run
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM
from tests.fakes.probe_llm import ProbeLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
JUDGED = "profile-fingerprint"  # what screen_batch computes from the profile and hands down

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _model() -> Iterator[None]:
    """Unless a test says otherwise, the model opens every job to Latin America."""
    with use_backend(LatamLLM()):
        yield


async def _round(
    sessions: Sessions,
    user_id: UUID,
    run_id: UUID,
    seconds: float = 30,
    workers: int = 2,
    max_jobs: int = 100,
    extraction_seconds: float = 0,
) -> ScreenStats:
    """`extraction_seconds` defaults to 0: a job needing extraction may start until the end,
    so the tests about failures and deadlines need no real 15 s of slack."""
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
    limits = RoundLimits(seconds, workers, max_jobs, 300, extraction_seconds)
    return await screen_round(sessions, run_id, user_id, judging, JUDGED, limits, NOW)


async def _rows(sessions: Sessions, run_id: UUID) -> dict[str, RunJob]:
    """The run's rows by job title."""
    async with sessions() as session:
        rows = await session.execute(
            select(Job.title, RunJob)
            .join(RunJob, RunJob.job_id == Job.id)
            .where(RunJob.run_id == run_id)
        )
        return {title: row for title, row in rows.all()}


async def test_screened_jobs_are_done_with_their_verdict_and_the_profile_fingerprint(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: LATAM_BODY)

    stats = await _round(committed_sessions, user_id, run_id)

    assert (stats.screened, stats.errors, stats.llm_calls) == (3, 0, 3)
    assert (stats.input_tokens, stats.output_tokens) == (30, 6)
    for row in (await _rows(committed_sessions, run_id)).values():
        assert (row.status, row.eligibility) == ("done", "eligible")
        assert row.screening_hash == JUDGED  # the profile fingerprint the round was given
        assert row.screened_at == NOW and row.claimed_at is None
        assert row.eligibility_quotes == ["Remote within Latin America"]


async def test_a_failing_job_waits_for_the_next_round_and_then_ends_failed(
    committed_sessions: Sessions,
):
    """Retrying at once would most likely meet the same provider trouble and hold a worker
    another job could use; the next round is the retry."""
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: LATAM_BODY)

    with use_backend(LatamLLM(failing_titles=("Role 1",))):
        first = await _round(committed_sessions, user_id, run_id)
        after_first = (await _rows(committed_sessions, run_id))["Role 1"]
        second = await _round(committed_sessions, user_id, run_id)
    rows = await _rows(committed_sessions, run_id)

    assert (first.screened, first.errors) == (2, 1)  # the others were not affected
    assert (after_first.status, after_first.attempts) == ("pending", 1)
    assert (second.screened, second.errors) == (0, 1)
    assert (rows["Role 1"].status, rows["Role 1"].attempts) == ("failed", 2)
    assert rows["Role 1"].last_error == "TimeoutError"
    assert rows["Role 0"].status == rows["Role 2"].status == "done"


async def test_a_job_that_breaks_after_extraction_fails_alone_and_the_round_goes_on(
    committed_sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """A crash outside extraction (rules, saving) must count as that job's failed attempt, not
    abort the call: otherwise one poison job would block the whole run for ever."""
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: LATAM_BODY)
    poison = (await _rows(committed_sessions, run_id))["Role 1"].job_id
    real_save = screen_module.save_verdict

    async def save_or_crash(session: AsyncSession, run_id: UUID, job_id: UUID, *args: Any) -> None:
        if job_id == poison:
            raise RuntimeError("boom")
        await real_save(session, run_id, job_id, *args)

    monkeypatch.setattr(screen_module, "save_verdict", save_or_crash)

    stats = await _round(committed_sessions, user_id, run_id)
    rows = await _rows(committed_sessions, run_id)

    assert stats.screened == 2  # the round finished instead of raising
    assert (rows["Role 1"].status, rows["Role 1"].attempts) == ("pending", 1)
    assert rows["Role 1"].last_error == "RuntimeError"
    assert rows["Role 0"].status == rows["Role 2"].status == "done"
    crashes = [r for r in caplog.records if r.getMessage() == "screening crashed"]
    assert len(crashes) == 1 and crashes[0].exc_info  # logged with the traceback


async def test_a_finished_job_is_never_screened_again(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    await _round(committed_sessions, user_id, run_id)

    assert await _round(committed_sessions, user_id, run_id) == ScreenStats()


async def test_every_worker_starts_at_once_and_they_share_the_rest(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 10)
    probe = ProbeLLM()

    with use_backend(probe):
        stats = await _round(committed_sessions, user_id, run_id, workers=3)

    assert probe.calls_started_while_first_waited == 3  # the opening wave started together
    assert probe.max_in_flight == 3  # parallel, but never beyond the number of workers
    assert stats.screened == 10


async def test_late_in_the_round_only_extracted_jobs_are_taken_and_it_ends_when_none_are_left(
    committed_sessions: Sessions,
):
    """Jobs 3 and 4 were extracted before (in another search); the others were not. With one
    worker and the time for extractions over once the first job is done, the round takes the
    first job, then only 3 and 4, and stops instead of waiting for its deadline."""
    user_id, run_id = await queue_run(committed_sessions, 6, lambda n: LATAM_BODY)
    rows = await _rows(committed_sessions, run_id)
    for title in ("Role 3", "Role 4"):
        assert (await extract_one(committed_sessions, rows[title].job_id)).extracted

    with use_backend(LatamLLM(delay=0.3)):
        started = anyio.current_time()
        stats = await _round(
            committed_sessions, user_id, run_id, seconds=5, workers=1, extraction_seconds=4.9
        )
        elapsed = anyio.current_time() - started
    rows = await _rows(committed_sessions, run_id)

    assert {title for title, row in rows.items() if row.status == "done"} == {
        "Role 0",
        "Role 3",
        "Role 4",
    }
    assert all(rows[title].attempts == 0 for title in ("Role 1", "Role 2", "Role 5"))
    assert (stats.llm_calls, stats.cache_hits) == (1, 2)
    assert elapsed < 2  # far from the 5 s deadline


async def test_a_job_the_deadline_cuts_after_its_fair_time_spends_an_attempt(
    committed_sessions: Sessions,
):
    """An extraction that does not fit in a round would be paid for and cut in every round:
    the cut counts, and the second one ends the job `failed`."""
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)

    with use_backend(LatamLLM(delay=5)):
        first = await _round(
            committed_sessions, user_id, run_id, seconds=0.3, extraction_seconds=0.2
        )
        after_first = list((await _rows(committed_sessions, run_id)).values())
        await _round(committed_sessions, user_id, run_id, seconds=0.3, extraction_seconds=0.2)
    rows = (await _rows(committed_sessions, run_id)).values()

    assert first.cuts == 2  # counted in the funnel, to spot a provider slower than a round
    assert {(row.status, row.attempts) for row in after_first} == {("pending", 1)}
    assert {(row.status, row.attempts, row.last_error) for row in rows} == {
        ("failed", 2, "RoundDeadline")
    }


async def test_a_job_taken_after_the_opening_wave_and_cut_goes_back_uncounted(
    committed_sessions: Sessions, monkeypatch: pytest.MonkeyPatch
):
    """Role 1 was extracted before, so the one worker takes it once Role 0 is done; saving it
    hangs past the deadline. It never had the whole round, so the cut is not its fault: the
    next round's opening wave gives it one."""
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    late = (await _rows(committed_sessions, run_id))["Role 1"].job_id
    assert (await extract_one(committed_sessions, late)).extracted
    real_save = screen_module.save_verdict

    async def hang(session: AsyncSession, run_id: UUID, job_id: UUID, *args: Any) -> None:
        if job_id == late:
            await anyio.sleep(30)
        await real_save(session, run_id, job_id, *args)

    monkeypatch.setattr(screen_module, "save_verdict", hang)

    with use_backend(LatamLLM(delay=0.3)):
        await _round(
            committed_sessions, user_id, run_id, seconds=1, workers=1, extraction_seconds=0.9
        )
    rows = await _rows(committed_sessions, run_id)

    assert rows["Role 0"].status == "done"
    assert (rows["Role 1"].status, rows["Role 1"].attempts) == ("pending", 0)


async def test_jobs_already_extracted_all_fit_in_one_round_even_with_a_slow_model(
    committed_sessions: Sessions,
):
    _, first_run = await queue_run(committed_sessions, 6, lambda n: LATAM_BODY)
    user_id, second_run = await queue_run(committed_sessions, 6, lambda n: LATAM_BODY)
    await _round(committed_sessions, user_id, first_run)  # fills the extraction cache

    with use_backend(LatamLLM(delay=5)):  # a call would blow the budget
        stats = await _round(committed_sessions, user_id, second_run, seconds=1)

    assert (stats.screened, stats.cache_hits, stats.llm_calls) == (6, 6, 0)


async def test_a_round_never_takes_more_jobs_than_its_safety_limit(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 8, lambda n: LATAM_BODY)

    stats = await _round(committed_sessions, user_id, run_id, workers=4, max_jobs=3)

    assert stats.screened == 3


async def test_what_the_source_declares_reaches_the_verdict(committed_sessions: Sessions):
    """Job 0 is fully remote and its text is silent; job 1 is only for people in Chile; job 2
    is only for Chile too, though its text says Latin America: the employer's policy wins."""
    declared = {
        0: {"modality": "remote", "residence_text": "anywhere", "body": "[description]\nBuild."},
        1: {"modality": "remote", "residence_text": "Chile", "body": "[description]\nBuild."},
        2: {"modality": "remote", "residence_text": "Chile", **LATAM_BODY},
    }
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: declared[n])

    await _round(committed_sessions, user_id, run_id)
    rows = await _rows(committed_sessions, run_id)

    assert rows["Role 0"].eligibility == "eligible"
    assert rows["Role 1"].eligibility == "not_eligible"
    assert rows["Role 2"].eligibility == "not_eligible"


async def test_more_workers_than_connections_still_screen_every_job(
    committed_sessions: Sessions, test_database_url: str
):
    """Workers hold a connection for milliseconds, so ten of them share two: the ones that find
    the pool busy wait their turn instead of failing."""
    user_id, run_id = await queue_run(committed_sessions, 20, lambda n: LATAM_BODY)
    engine = make_server_engine(test_database_url, pool_size=2)
    try:
        with use_backend(LatamLLM(delay=0.1)):
            stats = await _round(make_session_factory(engine), user_id, run_id, workers=10)
    finally:
        await engine.dispose()

    assert (stats.screened, stats.errors) == (20, 0)


def test_the_server_pool_never_opens_more_connections_than_its_size(test_database_url: str):
    engine = make_server_engine(test_database_url, pool_size=7)

    assert (engine.pool.size(), engine.pool._max_overflow) == (7, 0)  # pyright: ignore[reportAttributeAccessIssue]
