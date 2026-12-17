"""`ask_jobs`: one question over every job of the user, with the model scripted."""

from datetime import UTC, datetime
from uuid import UUID

import anyio
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.app.jobs.qa import answer_many
from src.config.constants import ASK_JOBS_MAX_ANSWERS
from src.config.settings import Settings
from src.core import clock
from src.core.errors import JobNotFoundError, QuestionRequiredError
from src.db.models import Job, RunJob
from src.llm import use_backend
from src.models.posting_qa import PostingAnswer
from src.tools.ask_jobs import _result, ask_jobs_tool
from src.tools.list_jobs import list_jobs_tool
from src.tools.record_decision import record_decision_tool
from src.tools.screen_batch import screen_batch_tool
from tests.factories import queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM
from tests.integration.test_screen_matching import ConnectionCountingLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)
HOSPITALS = "We build software for public hospitals."
Sessions = async_sessionmaker[AsyncSession]


def _body(n: int) -> dict[str, str]:
    """Job 0 says what the company does; the others do not."""
    extra = f" {HOSPITALS}" if n == 0 else ""
    return {"body": LATAM_BODY["body"] + extra}


def _answer(messages) -> PostingAnswer:  # type: ignore[no-untyped-def]
    """The model, read per posting: it answers only where the posting says it."""
    if HOSPITALS in messages[-1][1]:
        return PostingAnswer(
            status="answered", answer="Yes: software for public hospitals.", quotes=[HOSPITALS]
        )
    return PostingAnswer(status="not_mentioned", answer="", quotes=[])


async def _jobs(sessions: Sessions, count: int) -> tuple[UUID, list[str]]:
    """A screened run (every job eligible); the job ids in the list's order."""
    user_id, run_id = await queue_run(sessions, count, _body)
    with use_backend(LatamLLM()), clock.freeze(NOW):
        await screen_batch_tool(sessions, SETTINGS, user_id, str(run_id))
    async with sessions() as session:
        with clock.freeze(NOW):
            listed = await list_jobs_tool(session, [], SETTINGS, user_id)
    return user_id, [card.job_id for card in listed.items]


async def _decide(sessions: Sessions, user_id: UUID, job_ids: list[str], status: str) -> None:
    async with sessions() as session:
        with clock.freeze(NOW):
            await record_decision_tool(session, user_id, job_ids, status)  # pyright: ignore[reportArgumentType]
        await session.commit()


async def _ask(sessions: Sessions, user_id: UUID, question: str, job_ids: list[str] | None = None):  # type: ignore[no-untyped-def]
    async with sessions() as session:
        with clock.freeze(NOW):
            return await ask_jobs_tool(session, [], SETTINGS, user_id, question, job_ids or [])


async def _hospital_first(sessions: Sessions, ids: list[str]) -> list[str]:
    """The ids with the job whose posting names the hospitals first."""
    async with sessions() as session:
        jobs = await session.scalars(select(Job).where(Job.id.in_([UUID(i) for i in ids])))
        hospital = next(str(job.id) for job in jobs if HOSPITALS in job.raw_text)
    return [hospital, *(job_id for job_id in ids if job_id != hospital)]


async def test_every_list_but_the_filtered_one_is_asked_and_archived_jobs_go_last(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id, ids = await _jobs(committed_sessions, 5)
    hospital, filtered, saved, *_ = await _hospital_first(committed_sessions, ids)
    async with committed_sessions() as session:
        await session.execute(
            update(RunJob).where(RunJob.job_id == UUID(filtered)).values(prefilter_reason="too_old")
        )
        await session.commit()
    await _decide(committed_sessions, user_id, [hospital], "archived")
    await _decide(committed_sessions, user_id, [saved], "saved")
    fake_llm.script("job_qa", *[_answer] * 4)

    result = await _ask(committed_sessions, user_id, "Does the company have a social impact?")

    assert result.asked == 4  # 2 to review, 1 saved, 1 archived; the filtered one never
    [answer] = result.answers
    assert (answer.job_id, answer.in_list, answer.quotes) == (hospital, "archived", [HOSPITALS])
    assert (result.answers_total, result.not_answered, result.unchecked_job_ids) == (1, 3, [])
    assert len(result.not_answered_companies) == 3
    assert "your own knowledge and not the posting's" in result.next_step_hint


def _unclear(messages) -> PostingAnswer:  # type: ignore[no-untyped-def]
    """The model, where the posting touches the question without answering it."""
    if HOSPITALS in messages[-1][1]:
        return PostingAnswer(
            status="ambiguous", answer="It names hospitals, not its impact.", quotes=[HOSPITALS]
        )
    return PostingAnswer(status="not_mentioned", answer="", quotes=[])


async def test_an_unclear_answer_is_counted_with_the_silent_ones_never_listed(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id, ids = await _jobs(committed_sessions, 2)
    fake_llm.script("job_qa", _unclear, _unclear)

    result = await _ask(committed_sessions, user_id, "Does the company have a social impact?")

    assert (result.answers, result.answers_total, result.not_answered) == ([], 0, 2)
    assert "no posting answers it clearly" in result.next_step_hint


async def test_a_follow_up_asks_only_the_jobs_it_names(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id, ids = await _jobs(committed_sessions, 3)
    fake_llm.script("job_qa", _answer)

    result = await _ask(committed_sessions, user_id, "Do they pay in dollars?", [ids[1]])

    assert result.asked == 1 and len(fake_llm.calls_for("job_qa")) == 1


async def test_a_follow_up_naming_a_job_that_is_not_the_users_is_refused_by_its_id(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id, _ = await _jobs(committed_sessions, 2)
    stranger = "00000000-0000-0000-0000-00000000beef"

    with pytest.raises(JobNotFoundError, match=stranger):
        await _ask(committed_sessions, user_id, "Do they pay in dollars?", [stranger])
    assert fake_llm.calls_for("job_qa") == []


async def test_an_empty_question_is_refused_without_a_call(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id, _ = await _jobs(committed_sessions, 1)

    with pytest.raises(QuestionRequiredError):
        await _ask(committed_sessions, user_id, "  ")
    assert fake_llm.calls_for("job_qa") == []


async def test_no_connection_is_held_while_the_model_answers(
    committed_sessions: Sessions, engine: AsyncEngine
):
    user_id, _ = await _jobs(committed_sessions, 3)
    fake = ConnectionCountingLLM(engine)
    fake.script("job_qa", *[_answer] * 3)

    with use_backend(fake):
        await _ask(committed_sessions, user_id, "Does the company have a social impact?")

    assert fake.taken_during_calls == [0, 0, 0]


async def test_past_the_deadline_no_call_starts_and_a_failed_one_is_left_unchecked(
    fake_llm: FakeLLM,
):
    jobs = [Job(title=f"Role {n}", raw_text="Remote.", source="getonbrd") for n in range(3)]
    late = await answer_many(jobs, "Remote?", 2, anyio.current_time() - 1)
    assert late == [None, None, None] and fake_llm.calls_for("job_qa") == []

    fake_llm.script("job_qa", RuntimeError("provider down"))
    failed = await answer_many(jobs[:1], "Remote?", 2, anyio.current_time() + 60)
    assert failed == [None]  # left unchecked, never the whole call's failure


def test_a_question_every_posting_answers_returns_a_bounded_list():
    jobs = [
        (Job(title=f"Role {n}", company=f"C{n}", raw_text="", source="getonbrd"), "to_review")
        for n in range(ASK_JOBS_MAX_ANSWERS + 1)
    ]
    for n, (job, _) in enumerate(jobs):
        job.id = UUID(int=n + 1)
    remote = PostingAnswer(status="answered", answer="Yes, remote.", quotes=["Remote."])

    result = _result(jobs, [remote] * len(jobs))  # pyright: ignore[reportArgumentType]

    assert (len(result.answers), result.answers_total) == (ASK_JOBS_MAX_ANSWERS, 31)
    assert f"Only the first {ASK_JOBS_MAX_ANSWERS} of 31" in result.next_step_hint
