"""A verdict read with the current profile: reused while current, judged again alone if not.

The default model is the strict `FakeLLM`: a test that expects no call fails on any call.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import load_judging_profile
from src.app.screening.refresh import judge_with_current_profile
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screening_hash import screening_hash
from src.config.settings import Settings
from src.core.errors import JobNotFoundError, JobNotJudgedError
from src.db.models import Job, RunJob, SearchRun, User
from src.llm import use_backend
from tests.factories import queue_run
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)
Sessions = async_sessionmaker[AsyncSession]


async def _one_job(sessions: Sessions) -> tuple[UUID, UUID, UUID]:
    """(user_id, run_id, job_id) of a search with one job, not judged yet."""
    user_id, run_id = await queue_run(sessions, 1, lambda n: LATAM_BODY)
    async with sessions() as session:
        job_id = await session.scalar(select(RunJob.job_id).where(RunJob.run_id == run_id))
    assert job_id is not None
    return user_id, run_id, job_id


async def _screen(sessions: Sessions, user_id: UUID, run_id: UUID, judged_hash: str = "") -> None:
    """Judge the search's jobs, with the current profile's fingerprint unless one is given."""
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
    limits = RoundLimits(30, 1, 10, 300, 0)
    with use_backend(LatamLLM()):
        await screen_round(
            sessions, run_id, user_id, judging, judged_hash or screening_hash(judging), limits, NOW
        )


async def _judge(sessions: Sessions, user_id: UUID, job_id: str):  # type: ignore[no-untyped-def]
    return await judge_with_current_profile(sessions, SETTINGS, user_id, job_id, NOW)


async def test_a_verdict_made_with_the_current_profile_is_reused_without_a_call(
    committed_sessions: Sessions,
):
    user_id, run_id, job_id = await _one_job(committed_sessions)
    await _screen(committed_sessions, user_id, run_id)

    judgement = await _judge(committed_sessions, user_id, str(job_id))  # strict FakeLLM

    assert not judgement.judged_now
    assert (judgement.row.run_id, judgement.row.eligibility) == (run_id, "eligible")


async def test_a_verdict_made_with_an_older_profile_is_judged_again_alone(
    committed_sessions: Sessions,
):
    """The extraction is cached from the first verdict, so judging again calls no model."""
    user_id, run_id, job_id = await _one_job(committed_sessions)
    await _screen(committed_sessions, user_id, run_id, judged_hash="the-profile-before")

    judgement = await _judge(committed_sessions, user_id, str(job_id))  # strict FakeLLM

    assert judgement.judged_now
    assert judgement.row.run_id != run_id and judgement.row.eligibility == "eligible"
    async with committed_sessions() as session:
        run = await session.get_one(SearchRun, judgement.row.run_id)
        old = await session.get_one(RunJob, (run_id, job_id))
    assert run.kind == "single"
    assert old.screening_hash == "the-profile-before"  # the old verdict stays as it was


async def test_a_job_never_judged_for_the_user_is_judged_now(committed_sessions: Sessions):
    user_id, _, job_id = await _one_job(committed_sessions)

    with use_backend(LatamLLM()):
        judgement = await _judge(committed_sessions, user_id, str(job_id))

    assert judgement.judged_now and judgement.row.status == "done"
    assert judgement.job.id == job_id


async def test_a_job_that_cannot_be_judged_now_says_so_and_can_be_asked_again(
    committed_sessions: Sessions,
):
    user_id, _, job_id = await _one_job(committed_sessions)

    with use_backend(LatamLLM(failing_titles=("Role 0",))), pytest.raises(JobNotJudgedError):
        await _judge(committed_sessions, user_id, str(job_id))
    with use_backend(LatamLLM()):
        judgement = await _judge(committed_sessions, user_id, str(job_id))

    assert judgement.row.status == "done"  # a second ask makes a second run


@pytest.mark.parametrize("job_id", ["3", str(uuid4())])
async def test_a_position_or_an_unknown_id_is_not_found(committed_sessions: Sessions, job_id: str):
    user_id, _, _ = await _one_job(committed_sessions)

    with pytest.raises(JobNotFoundError, match="not its position"):
        await _judge(committed_sessions, user_id, job_id)


async def test_a_job_another_user_pasted_is_not_found(committed_sessions: Sessions):
    user_id, _, _ = await _one_job(committed_sessions)
    async with committed_sessions() as session:
        friend = User(external_id="friend")
        session.add(friend)
        await session.flush()
        pasted = Job(
            source="pasted",
            external_id="pasted-1",
            owner_user_id=friend.id,
            title="Private role",
            raw_text="A posting a recruiter sent privately.",
            content_hash="h",
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
        session.add(pasted)
        await session.commit()

    with pytest.raises(JobNotFoundError):
        await _judge(committed_sessions, user_id, str(pasted.id))
