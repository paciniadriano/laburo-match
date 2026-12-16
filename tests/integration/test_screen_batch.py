import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import anyio
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.screening.report import build_screen_result
from src.config.settings import Settings
from src.core import clock
from src.core.errors import RunExpiredError, RunNotFoundError
from src.db.models import RunJob, SearchRun
from src.llm import use_backend
from src.models.job_card import JobCard
from src.models.screening import ScreenBatchResult
from src.tools.list_jobs import list_jobs_tool
from src.tools.screen_batch import screen_batch_tool
from tests.factories import queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM
from tests.fakes.progress import HeardProgress

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None).model_copy(
    update={"screen_max_jobs_per_call": 2, "llm_concurrency": 2}
)

Sessions = async_sessionmaker[AsyncSession]


async def _call(sessions: Sessions, user_id: UUID, run_id: UUID) -> ScreenBatchResult:
    with clock.freeze(NOW):
        return await screen_batch_tool(sessions, SETTINGS, user_id, str(run_id))


async def _listed(sessions: Sessions, user_id: UUID, limit: int = 10) -> list[JobCard]:
    """The cards the user sees: `screen_batch` judges, `list_jobs` shows."""
    with clock.freeze(NOW):
        async with sessions() as session:
            return (await list_jobs_tool(session, [], SETTINGS, user_id, limit=limit)).items


async def _rows(sessions: Sessions, run_id: UUID) -> list[RunJob]:
    async with sessions() as session:
        rows = await session.scalars(select(RunJob).where(RunJob.run_id == run_id))
        return list(rows)


async def test_every_call_shows_the_best_jobs_so_far_and_the_last_one_says_it_is_done(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 5, lambda n: LATAM_BODY)
    model = LatamLLM()

    with use_backend(model):
        first = await _call(committed_sessions, user_id, run_id)
        second = await _call(committed_sessions, user_id, run_id)
        last = await _call(committed_sessions, user_id, run_id)

    # The safety limit of 2 jobs per round stands in for the time budget here.
    assert (first.status, first.processed, first.remaining) == ("partial", 2, 3)
    assert (second.status, second.processed, second.remaining) == ("partial", 4, 1)
    # More is left: the host is sent back at once, with nothing to tell the user yet.
    assert "3 jobs of this search are not analyzed yet" in first.next_step_hint
    assert "Tell the user" not in first.next_step_hint
    assert first.disclaimer  # an estimate, also when partial
    assert (last.status, last.processed, last.remaining, last.failed) == ("done", 5, 0, 0)
    assert "Every job of this search is analyzed" in last.next_step_hint  # the host says so
    assert last.eligible_total == 5 and len(await _listed(committed_sessions, user_id)) == 5
    assert "not legal advice" in last.disclaimer
    assert model.calls == 5  # each job was extracted once, whichever call screened it
    async with committed_sessions() as session:
        run = await session.get_one(SearchRun, run_id)
    assert run.status == "done"
    assert (run.funnel["screened"], run.funnel["llm_calls"]) == (5, 5)
    assert (run.funnel["input_tokens"], run.funnel["output_tokens"]) == (50, 10)
    assert run.funnel["screen_ms"] >= 0  # measured, to tune the round and the concurrency


async def test_a_round_shows_no_jobs_and_list_jobs_shows_them_eligible_first_ten_a_page(
    committed_sessions: Sessions,
):
    # Even jobs quote their restriction (eligible); odd ones do not, so it is only inferred.
    user_id, run_id = await queue_run(
        committed_sessions, 12, lambda n: LATAM_BODY if n % 2 == 0 else {}
    )
    settings = SETTINGS.model_copy(update={"screen_max_jobs_per_call": 15})

    with use_backend(LatamLLM()), clock.freeze(NOW):
        result = await screen_batch_tool(committed_sessions, settings, user_id, str(run_id))

    assert result.status == "done"
    assert (result.eligible_total, result.doubtful_total) == (6, 6)
    assert "list_jobs" in result.next_step_hint  # no questions: show the jobs now
    cards = await _listed(committed_sessions, user_id)
    assert [card.eligibility for card in cards] == ["eligible"] * 6 + ["doubtful"] * 4
    card = cards[0]
    assert card.source == "Get on Board" and card.apply_url.startswith("https://")
    assert card.quotes == ["Remote within Latin America"]


async def test_discards_and_not_eligible_jobs_are_counted_by_reason(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: LATAM_BODY)
    async with committed_sessions() as session:
        rows = list(await session.scalars(select(RunJob).order_by(RunJob.position)))
        rows[0].prefilter_reason, rows[0].status = "too_old", "done"
        rows[1].status, rows[1].eligibility = "done", "not_eligible"
        rows[2].status, rows[2].eligibility = "done", "doubtful"
        rows[2].profile_questions = ["Do you have US work authorization?"]
        await session.commit()

    async with committed_sessions() as session:
        result = await build_screen_result(session, run_id, user_id, "judged")

    assert result.discarded == {"too_old": 1, "not_eligible": 1}
    assert result.processed == 2  # the prefilter discard was never screened
    assert result.profile_questions == ["Do you have US work authorization?"]
    assert "Do not show jobs yet" in result.next_step_hint  # questions come first


async def test_jobs_another_call_is_processing_never_send_the_host_back(
    committed_sessions: Sessions,
):
    # A call that finds nothing to take would be called again and again until those claims
    # end; only jobs nobody took are worth another call.
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    async with committed_sessions() as session:
        rows = list(await session.scalars(select(RunJob).order_by(RunJob.position)))
        rows[0].status, rows[0].eligibility = "done", "eligible"
        rows[1].status, rows[1].claimed_at = "processing", NOW
        await session.commit()

    async with committed_sessions() as session:
        result = await build_screen_result(session, run_id, user_id, "judged")

    assert result.remaining == 1
    assert "not analyzed yet" not in result.next_step_hint
    assert "Tell the user the totals" in result.next_step_hint


async def test_a_search_with_nothing_open_ends_saying_why_and_what_would_change_it(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: LATAM_BODY)
    async with committed_sessions() as session:
        await session.execute(
            update(RunJob)
            .where(RunJob.run_id == run_id)
            .values(prefilter_reason="too_old", status="done")
        )
        await session.commit()

    result = await _call(committed_sessions, user_id, run_id)

    assert result.status == "done"
    assert "No job of this search is open to the user" in result.next_step_hint
    assert "3 were published more than" in result.next_step_hint


async def test_a_search_with_an_open_job_does_not_explain_its_discards(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    async with committed_sessions() as session:
        rows = list(await session.scalars(select(RunJob).order_by(RunJob.position)))
        rows[0].prefilter_reason, rows[0].status = "too_old", "done"
        rows[1].status, rows[1].eligibility = "done", "eligible"
        await session.commit()

    result = await _call(committed_sessions, user_id, run_id)

    assert "No job of this search is open" not in result.next_step_hint
    assert len(result.discard_reasons) == 1  # still said, with its values
    assert result.discard_reasons[0].startswith("1 were published more than 30 days ago")
    assert "discard_reasons" in result.next_step_hint


async def test_two_simultaneous_calls_never_process_the_same_job(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 6, lambda n: LATAM_BODY)
    settings = SETTINGS.model_copy(update={"screen_max_jobs_per_call": 3})
    model = LatamLLM(delay=0.05)

    with use_backend(model), clock.freeze(NOW):
        await asyncio.gather(
            *(
                screen_batch_tool(committed_sessions, settings, user_id, str(run_id))
                for _ in range(2)
            )
        )

    assert model.calls == 6  # a job screened twice would show up as an extra model call
    assert {row.status for row in await _rows(committed_sessions, run_id)} == {"done"}


async def test_a_cancelled_call_gives_its_claims_back(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 4, lambda n: LATAM_BODY)
    model = LatamLLM(delay=30)  # the host gives up long before the model answers

    with use_backend(model):
        call = asyncio.create_task(_call(committed_sessions, user_id, run_id))
        await asyncio.wait_for(model.started.wait(), timeout=5)
        claimed_while_running = sum(
            row.status == "processing" for row in await _rows(committed_sessions, run_id)
        )
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call

    rows = await _rows(committed_sessions, run_id)
    assert claimed_while_running == 2  # the opening wave: one job per worker
    assert {(row.status, row.attempts) for row in rows} == {("pending", 0)}


async def test_cancelling_the_way_the_server_does_still_releases_the_claims(
    committed_sessions: Sessions,
):
    """FastMCP runs on anyio, whose cancellation is not one-shot like `Task.cancel()`: inside a
    cancelled scope every `await` raises again, so the release only works if it is shielded."""
    user_id, run_id = await queue_run(committed_sessions, 4, lambda n: LATAM_BODY)
    model = LatamLLM(delay=30)
    scope = anyio.CancelScope()

    async def run_tool() -> None:
        with scope:
            await _call(committed_sessions, user_id, run_id)

    async def cancel_when_the_model_is_called() -> None:
        await model.started.wait()
        scope.cancel()

    with use_backend(model):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(run_tool)
            tasks.start_soon(cancel_when_the_model_is_called)

    rows = await _rows(committed_sessions, run_id)
    assert {(row.status, row.attempts) for row in rows} == {("pending", 0)}


async def test_a_job_failing_twice_ends_failed_and_the_run_still_finishes(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 3, lambda n: LATAM_BODY)
    settings = SETTINGS.model_copy(update={"screen_max_jobs_per_call": 10})

    with use_backend(LatamLLM(failing_titles=("Role 1",))), clock.freeze(NOW):
        first = await screen_batch_tool(committed_sessions, settings, user_id, str(run_id))
        last = await screen_batch_tool(committed_sessions, settings, user_id, str(run_id))

    # A round never retries a job: the failed one waits for the next call, which settles it.
    assert (first.status, first.processed, first.failed, first.remaining) == ("partial", 2, 0, 1)
    assert (last.status, last.processed, last.failed, last.remaining) == ("done", 2, 1, 0)
    assert len(await _listed(committed_sessions, user_id)) == 2


async def test_a_finished_run_can_be_asked_again_without_new_work(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    model = LatamLLM()
    with use_backend(model):
        first = await _call(committed_sessions, user_id, run_id)
        again = await _call(committed_sessions, user_id, run_id)

    assert first.status == again.status == "done"
    assert first == again
    assert model.calls == 2


async def test_another_users_run_and_garbage_ids_are_not_found(committed_sessions: Sessions):
    _, run_id = await queue_run(committed_sessions, 1)
    stranger = uuid4()

    with pytest.raises(RunNotFoundError):
        await _call(committed_sessions, stranger, run_id)
    with pytest.raises(RunNotFoundError):
        with clock.freeze(NOW):
            await screen_batch_tool(committed_sessions, SETTINGS, stranger, "3")  # a position


async def test_an_expired_run_is_refused(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 1)

    with pytest.raises(RunExpiredError), clock.freeze(NOW + timedelta(hours=25)):
        await screen_batch_tool(committed_sessions, SETTINGS, user_id, str(run_id))


async def _rename(sessions: Sessions, run_id: UUID, titles: dict[int, str]) -> None:
    """Give the run's jobs real titles (by position): `queue_run` names them "Role n"."""
    from src.db.models import Job

    async with sessions() as session:
        for position, title in titles.items():
            job_id = await session.scalar(
                select(RunJob.job_id).where(RunJob.run_id == run_id, RunJob.position == position)
            )
            await session.execute(update(Job).where(Job.id == job_id).values(title=title))
        await session.commit()


async def _set_bands(sessions: Sessions, run_id: UUID, bands: dict[int, str | None]) -> None:
    """Give the run's screened jobs a fit band (by position), as matching would."""
    async with sessions() as session:
        for position, band in bands.items():
            await session.execute(
                update(RunJob)
                .where(RunJob.run_id == run_id, RunJob.position == position)
                .values(fit_band=band)
            )
        await session.commit()


async def test_among_eligible_jobs_the_band_comes_before_the_newest(committed_sessions: Sessions):
    newest_first = lambda n: {**LATAM_BODY, "posted_at": NOW - timedelta(days=n)}  # noqa: E731
    user_id, run_id = await queue_run(committed_sessions, 3, newest_first)
    await _rename(committed_sessions, run_id, {1: "Newest", 2: "Middle", 3: "Oldest"})
    with use_backend(LatamLLM()):
        await _call(committed_sessions, user_id, run_id)
        await _call(committed_sessions, user_id, run_id)  # this file's rounds take 2 jobs
    await _set_bands(committed_sessions, run_id, {1: "low", 2: None, 3: "high"})

    # High first, then Low, then no band (a posting listing no requirement), whatever their age.
    cards = await _listed(committed_sessions, user_id)
    assert [card.title for card in cards] == ["Oldest", "Newest", "Middle"]


async def test_the_closest_title_only_breaks_a_tie(committed_sessions: Sessions):
    same_day = lambda n: {**LATAM_BODY, "posted_at": NOW - timedelta(days=1)}  # noqa: E731
    user_id, run_id = await queue_run(committed_sessions, 2, same_day)
    await _rename(
        committed_sessions, run_id, {1: "Desarrollador Oracle", 2: "Full-Stack Developer"}
    )
    with use_backend(LatamLLM()):
        await _call(committed_sessions, user_id, run_id)
    await _set_bands(committed_sessions, run_id, {1: "medium", 2: "medium"})

    # The sample profile looks for a Full-Stack Developer.
    assert [card.title for card in await _listed(committed_sessions, user_id)] == [
        "Full-Stack Developer",
        "Desarrollador Oracle",
    ]


async def test_a_common_gap_is_asked_by_one_search_only_and_stays_through_its_rounds(
    committed_sessions: Sessions,
):
    """ "Spring Boot: no" came back in the next search: whatever the answer, a later search
    never asks again what an earlier one asked."""
    from tests.integration.test_screen_matching import LINKS, OPEN_JOB, SPLIT

    one_worker = SETTINGS.model_copy(update={"llm_concurrency": 1})
    user_id, monday = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    fake = FakeLLM()
    fake.script("job_extraction", OPEN_JOB, OPEN_JOB)
    fake.script("requirement_split", SPLIT, SPLIT)
    fake.script("requirement_linking", LINKS)
    async with committed_sessions() as session:
        tuesday = SearchRun(user_id=user_id, kind="search", expires_at=NOW + timedelta(hours=24))
        session.add(tuesday)
        await session.flush()
        job_ids = await session.scalars(select(RunJob.job_id).where(RunJob.run_id == monday))
        for position, job_id in enumerate(job_ids, start=1):
            session.add(
                RunJob(run_id=tuesday.id, job_id=job_id, user_id=user_id, position=position)
            )
        await session.commit()

    with use_backend(fake), clock.freeze(NOW):
        first = await screen_batch_tool(committed_sessions, one_worker, user_id, str(monday))
        again = await screen_batch_tool(committed_sessions, one_worker, user_id, str(monday))
        later = await screen_batch_tool(committed_sessions, one_worker, user_id, str(tuesday.id))

    assert [gap.item for gap in first.common_gaps] == ["Kubernetes"]
    assert [gap.item for gap in again.common_gaps] == ["Kubernetes"]  # same search: same ones
    assert later.common_gaps == [] and later.eligible_total == 2  # judged, not asked again
    async with committed_sessions() as session:
        assert (await session.get_one(SearchRun, monday)).asked_gaps == ["kubernetes"]


async def test_each_verdict_saved_reports_how_many_jobs_of_the_round_are_checked(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    heard = HeardProgress()

    with use_backend(LatamLLM()), clock.freeze(NOW):
        await screen_batch_tool(committed_sessions, SETTINGS, user_id, str(run_id), heard)

    assert sorted(heard.reports) == [
        ("Checked 1 of 2 jobs…", 1, 2),
        ("Checked 2 of 2 jobs…", 2, 2),
    ]
