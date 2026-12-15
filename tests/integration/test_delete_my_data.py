"""`delete_my_data`: a first call deletes nothing and gives a code; only that code deletes,
everything of the user's and nothing of anyone else's."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.drafting.run import thread_id
from src.app.profile.seed import LOCAL_USER
from src.config.settings import Settings
from src.core import clock
from src.core.errors import ConfirmationInvalidError
from src.db.checkpointer import open_checkpointer, setup_checkpointer
from src.db.models import Decision, Draft, Evidence, Job, RunJob, SearchRun, User
from src.tools.delete_my_data import delete_my_data_tool
from tests.factories import queue_run

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def saver(test_database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    setup_checkpointer(test_database_url)
    async with open_checkpointer(test_database_url) as saver:
        yield saver


def _thread(name: str) -> RunnableConfig:
    return RunnableConfig(configurable={"thread_id": name, "checkpoint_ns": ""})


async def _pasted(session: AsyncSession, owner: UUID, name: str) -> Job:
    job = Job(
        source="pasted",
        external_id=name,
        owner_user_id=owner,
        title="Frontend Engineer",
        raw_text="React",
        content_hash=name,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    session.add(job)
    await session.flush()
    return job


async def _two_users(sessions: Sessions, saver: AsyncPostgresSaver) -> tuple[UUID, UUID, str]:
    """Ana (the local user: profile, a search, a pasted posting, a decision and a letter paused
    in its second version) and Beto (a pasted posting and a decision on a shared job). Returns
    their ids and the thread Ana's paused letter left."""
    ana, run_id = await queue_run(sessions, 2)
    async with sessions() as session:
        beto = User(external_id="U-beto")
        session.add(beto)
        await session.flush()
        shared = await session.scalar(select(RunJob.job_id).where(RunJob.run_id == run_id))
        assert shared is not None
        mine = await _pasted(session, ana, "ana-posting")
        await _pasted(session, beto.id, "beto-posting")
        for user_id in (ana, beto.id):
            session.add(Decision(user_id=user_id, job_id=shared, status="saved", updated_at=NOW))
        draft = Draft(user_id=ana, job_id=mine.id, version=2, updated_at=NOW)
        session.add(draft)
        await session.commit()
        beto_id, draft_id = beto.id, draft.id
    paused = thread_id(draft_id, 2)
    await saver.aput(_thread(paused), empty_checkpoint(), {}, {})
    return ana, beto_id, paused


async def _rows(sessions: Sessions, model: type, user_column: str, user_id: UUID) -> int:
    async with sessions() as session:
        column = getattr(model, user_column)
        return (await session.scalar(select(func.count()).where(column == user_id))) or 0


async def test_the_first_call_deletes_nothing_and_says_what_would_go(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    ana, _, paused = await _two_users(committed_sessions, saver)

    with clock.freeze(NOW):
        result = await delete_my_data_tool(committed_sessions, SETTINGS, saver, LOCAL_USER)

    assert result.status == "confirm" and len(result.code) == 6
    assert result.stored["searches"] == 1
    assert result.stored["pasted postings"] == 1
    assert result.stored["saved, discarded or applied jobs"] == 1
    assert result.stored["letters"] == 1
    assert result.stored["profile items"] > 0
    assert await _rows(committed_sessions, User, "id", ana) == 1
    assert await saver.aget_tuple(_thread(paused)) is not None


async def test_a_wrong_or_expired_code_deletes_nothing(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    ana, _, _ = await _two_users(committed_sessions, saver)
    with clock.freeze(NOW):
        code = (await delete_my_data_tool(committed_sessions, SETTINGS, saver, LOCAL_USER)).code

    for given, at in (("ABC234", NOW), (code, NOW + timedelta(minutes=21))):
        with pytest.raises(ConfirmationInvalidError), clock.freeze(at):
            await delete_my_data_tool(committed_sessions, SETTINGS, saver, LOCAL_USER, given)

    assert await _rows(committed_sessions, User, "id", ana) == 1


async def test_the_code_deletes_everything_of_the_users_and_nothing_of_anyone_elses(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    ana, beto, paused = await _two_users(committed_sessions, saver)
    with clock.freeze(NOW):
        code = (await delete_my_data_tool(committed_sessions, SETTINGS, saver, LOCAL_USER)).code

    with clock.freeze(NOW + timedelta(minutes=3)):
        result = await delete_my_data_tool(
            committed_sessions,
            SETTINGS,
            saver,
            LOCAL_USER,
            code.lower(),  # typed in lowercase
        )
        again = await delete_my_data_tool(committed_sessions, SETTINGS, saver, LOCAL_USER, code)

    assert result.status == "deleted" and again.status == "nothing_stored"
    for model, column in (
        (User, "id"),
        (Evidence, "user_id"),
        (SearchRun, "user_id"),
        (RunJob, "user_id"),
        (Decision, "user_id"),
        (Draft, "user_id"),
        (Job, "owner_user_id"),
    ):
        assert await _rows(committed_sessions, model, column, ana) == 0, model.__name__
    assert await saver.aget_tuple(_thread(paused)) is None
    # Beto keeps everything, and the shared jobs stay for everyone.
    assert await _rows(committed_sessions, Job, "owner_user_id", beto) == 1
    assert await _rows(committed_sessions, Decision, "user_id", beto) == 1
    async with committed_sessions() as session:
        shared = await session.scalar(
            select(func.count()).select_from(Job).where(Job.owner_user_id.is_(None))
        )
    assert shared == 2


async def test_a_caller_with_no_account_is_told_nothing_is_stored(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    result = await delete_my_data_tool(committed_sessions, SETTINGS, saver, f"U-{uuid4()}")

    assert (result.status, result.stored) == ("nothing_stored", {})
