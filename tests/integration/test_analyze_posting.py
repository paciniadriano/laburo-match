"""`analyze_posting` from end to end: a pasted posting judged privately, once per text."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.jobs.showing import visible_job
from src.config.settings import Settings
from src.core import clock
from src.core.errors import JobNotFoundError, NotAJobPostingError, ProfileRequiredError
from src.db.models import Job, SearchRun, User
from src.tools.analyze_posting import analyze_posting_tool
from tests.factories import make_facts, make_restriction, queue_run
from tests.fakes.fake_llm import FakeLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)
POSTING = "Frontend Engineer\n\nRemote within Latin America. Build user interfaces in React."
OPEN = make_facts(restrictions=[make_restriction()])  # quotes "Remote within Latin America"
Sessions = async_sessionmaker[AsyncSession]


async def _user(sessions: Sessions) -> UUID:
    user_id, _ = await queue_run(sessions, 0)  # the sample user, with a complete profile
    return user_id


async def _paste(  # type: ignore[no-untyped-def]
    sessions: Sessions, user_id: UUID, text: str = POSTING, url: str = "", company: str = ""
):
    with clock.freeze(NOW):
        return await analyze_posting_tool(sessions, SETTINGS, user_id, text, url, company)


async def test_a_pasted_posting_is_judged_privately_with_its_link(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id = await _user(committed_sessions)
    fake_llm.script("job_extraction", OPEN)

    result = await _paste(committed_sessions, user_id, url="https://jobs.example.com/1")

    assert (result.title, result.source) == ("Frontend Engineer", "Pasted by you")
    assert result.eligibility == "eligible" and result.verdict.startswith("You may apply")
    assert result.apply_url == "https://jobs.example.com/1"
    async with committed_sessions() as session:
        job = await session.get_one(Job, UUID(result.job_id))
        kinds = (await session.scalars(select(SearchRun.kind))).all()
    assert (job.source, job.owner_user_id) == ("pasted", user_id)
    assert "single" in kinds


async def test_the_same_text_again_is_the_same_job_and_costs_no_call(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id = await _user(committed_sessions)
    fake_llm.script("job_extraction", OPEN)  # once: a second extraction would fail
    first = await _paste(committed_sessions, user_id)

    again = await _paste(committed_sessions, user_id, url="https://jobs.example.com/1")

    assert again.job_id == first.job_id
    assert again.apply_url == "https://jobs.example.com/1"  # a link given now fills the gap
    assert len(fake_llm.calls_for("job_extraction")) == 1
    async with committed_sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 1


async def test_a_text_that_is_not_a_posting_says_so(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id = await _user(committed_sessions)
    fake_llm.script("job_extraction", make_facts(is_job_posting=False))

    with pytest.raises(NotAJobPostingError):
        await _paste(committed_sessions, user_id, "Ten tips to improve your CV\n\nFirst, ...")


async def test_another_user_cannot_see_a_pasted_job(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id = await _user(committed_sessions)
    fake_llm.script("job_extraction", OPEN)
    pasted = await _paste(committed_sessions, user_id)
    async with committed_sessions() as session:
        friend = User(external_id="friend")
        session.add(friend)
        await session.commit()

    async with committed_sessions() as session:
        with pytest.raises(JobNotFoundError):
            await visible_job(session, friend.id, pasted.job_id)  # every job tool asks here
        assert (await visible_job(session, user_id, pasted.job_id)).title == "Frontend Engineer"


async def test_without_a_complete_profile_nothing_is_stored(committed_sessions: Sessions):
    async with committed_sessions() as session:
        newcomer = User(external_id="newcomer")
        session.add(newcomer)
        await session.commit()

    with pytest.raises(ProfileRequiredError):
        await _paste(committed_sessions, newcomer.id)
    async with committed_sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 0


async def test_the_company_the_host_read_is_kept_only_when_the_text_writes_it(
    committed_sessions: Sessions, fake_llm: FakeLLM
):
    user_id = await _user(committed_sessions)
    fake_llm.script("job_extraction", OPEN)  # once: the same text is the same job
    text = POSTING + "\n\nAbout Nimbus Labs: we build tools."

    guessed = await _paste(committed_sessions, user_id, text, company="Globant")
    assert guessed.company == ""  # not in the text: the letter would greet the wrong company
    named = await _paste(committed_sessions, user_id, text, company="Nimbus Labs")
    assert named.job_id == guessed.job_id and named.company == "Nimbus Labs"
    again = await _paste(committed_sessions, user_id, text)  # no company now: the one kept stays
    assert again.company == "Nimbus Labs"
