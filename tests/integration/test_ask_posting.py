"""`ask_posting` from end to end, with the model scripted."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core import clock
from src.core.errors import JobNotFoundError, QuestionRequiredError
from src.db.models import RunJob
from src.models.posting_qa import PostingAnswer
from src.tools.ask_posting import ask_posting_tool
from tests.factories import queue_run
from tests.fakes.fake_llm import FakeLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
BODY = {"body": "[description]\nRemote within Latin America. Salary: USD 4,000 per month."}
Sessions = async_sessionmaker[AsyncSession]


async def _job(sessions: Sessions) -> tuple[UUID, UUID]:
    user_id, run_id = await queue_run(sessions, 1, lambda n: BODY)
    async with sessions() as session:
        job_id = await session.scalar(select(RunJob.job_id).where(RunJob.run_id == run_id))
    assert job_id is not None
    return user_id, job_id


async def _ask(sessions: Sessions, user_id: UUID, job_id: str, question: str):  # type: ignore[no-untyped-def]
    async with sessions() as session:
        with clock.freeze(NOW):
            return await ask_posting_tool(session, [], user_id, job_id, question)


async def test_the_answer_comes_with_the_posting_s_words(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id, job_id = await _job(committed_sessions)
    fake_llm.script(
        "job_qa",
        PostingAnswer(
            status="answered",
            answer="Yes: USD 4,000 a month.",
            quotes=["Salary: USD 4,000 per month."],
        ),
    )

    result = await _ask(committed_sessions, user_id, str(job_id), "Do they pay in dollars?")

    assert (result.status, result.quotes) == ("answered", ["Salary: USD 4,000 per month."])
    [call] = fake_llm.calls_for("job_qa")
    sent = call.messages[-1][1]
    assert sent.startswith("<job_question>") and sent.rstrip().endswith("</job_question>")
    assert "Do they pay in dollars?" in sent  # the question travels fenced, as data


async def test_an_empty_question_is_refused_without_a_call(committed_sessions: Sessions):
    user_id, job_id = await _job(committed_sessions)

    with pytest.raises(QuestionRequiredError):
        await _ask(committed_sessions, user_id, str(job_id), "   ")


async def test_a_card_position_is_not_a_job_id(committed_sessions: Sessions):
    user_id, _ = await _job(committed_sessions)

    with pytest.raises(JobNotFoundError, match="not its position"):
        await _ask(committed_sessions, user_id, "3", "Do they pay in dollars?")
