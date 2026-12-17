"""`list_jobs` with decisions: every job is in one list, and a decision list is the user's own
record, kept whatever the job's age, the profile it was judged with or the source closing it."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.screening.cards import OLDER_PROFILE_BADGE
from src.config.settings import Settings
from src.core import clock
from src.db.models import Job, Profile, RunJob
from src.llm import use_backend
from src.models.decisions import DecisionStatus
from src.sources.base import JobSource
from src.tools.list_jobs import list_jobs_tool
from src.tools.record_decision import record_decision_tool
from src.tools.screen_batch import screen_batch_tool
from tests.factories import make_source_job, queue_run
from tests.fakes.fake_source import IndexedFakeSource
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)  # when `queue_run` stores the jobs
SETTINGS = Settings.from_env_file(None)

Sessions = async_sessionmaker[AsyncSession]


async def _screened_jobs(sessions: Sessions, jobs: int) -> tuple[UUID, list[UUID]]:
    """The sample user's screened run (all eligible); job ids by position ("Role 0" first)."""
    user_id, run_id = await queue_run(sessions, jobs, lambda n: LATAM_BODY)
    with use_backend(LatamLLM()), clock.freeze(NOW):
        await screen_batch_tool(sessions, SETTINGS, user_id, str(run_id))
    async with sessions() as session:
        ids = await session.scalars(
            select(RunJob.job_id).where(RunJob.run_id == run_id).order_by(RunJob.position)
        )
        return user_id, list(ids)


async def _decide(
    sessions: Sessions, user_id: UUID, job_id: UUID, status: DecisionStatus, at: datetime = NOW
) -> None:
    async with sessions() as session:
        with clock.freeze(at):
            await record_decision_tool(session, user_id, [str(job_id)], status)
        await session.commit()


async def _list(
    sessions: Sessions,
    user_id: UUID,
    status: str = "to_review",
    sources: list[JobSource] | None = None,
    at: datetime = NOW,
    limit: int = 10,
    after: str = "",
):
    async with sessions() as session:
        with clock.freeze(at):
            result = await list_jobs_tool(
                session,
                sources or [],
                SETTINGS,
                user_id,
                status,  # pyright: ignore[reportArgumentType]
                limit,
                after,
            )
        await session.commit()
        return result


async def test_a_decided_job_leaves_the_review_list_for_its_decisions_list(
    committed_sessions: Sessions,
):
    user_id, (first, second, third) = await _screened_jobs(committed_sessions, 3)

    await _decide(committed_sessions, user_id, first, "saved")
    await _decide(committed_sessions, user_id, second, "archived")

    to_review = await _list(committed_sessions, user_id)
    saved = await _list(committed_sessions, user_id, "saved")
    archived = await _list(committed_sessions, user_id, "archived")
    assert [item.job_id for item in to_review.items] == [str(third)]
    assert [(i.job_id, i.decision, i.eligibility) for i in saved.items] == [
        (str(first), "saved", "eligible")  # the full card, with what the user decided
    ]
    assert [item.job_id for item in archived.items] == [str(second)]
    assert (await _list(committed_sessions, user_id, "applied")).total == 0


async def test_a_left_out_job_the_user_saves_leaves_the_filtered_list(
    committed_sessions: Sessions,
):
    # The user says the verdict is wrong and keeps the job: it is in one list, theirs.
    user_id, (job_id,) = await _screened_jobs(committed_sessions, 1)
    async with committed_sessions() as session:
        await session.execute(
            update(RunJob).where(RunJob.job_id == job_id).values(eligibility="not_eligible")
        )
        await session.commit()
    assert (await _list(committed_sessions, user_id, "filtered")).total == 1

    await _decide(committed_sessions, user_id, job_id, "saved")

    assert (await _list(committed_sessions, user_id, "filtered")).total == 0
    saved = await _list(committed_sessions, user_id, "saved")
    assert [item.eligibility for item in saved.items] == ["not_eligible"]


async def test_the_latest_decision_comes_first_however_old_the_job_is(
    committed_sessions: Sessions,
):
    user_id, (older, newer) = await _screened_jobs(committed_sessions, 2)
    await _decide(committed_sessions, user_id, older, "applied", NOW)
    await _decide(committed_sessions, user_id, newer, "applied", NOW + timedelta(hours=1))
    async with committed_sessions() as session:  # far past the profile's maximum age
        await session.execute(
            update(Job).where(Job.id == older).values(posted_at=NOW - timedelta(days=365))
        )
        await session.commit()

    applied = await _list(committed_sessions, user_id, "applied")

    assert [item.job_id for item in applied.items] == [str(newer), str(older)]
    assert applied.total == 2


async def test_a_verdict_from_an_older_profile_stays_with_a_badge(committed_sessions: Sessions):
    user_id, (job_id,) = await _screened_jobs(committed_sessions, 1)
    await _decide(committed_sessions, user_id, job_id, "saved")
    async with committed_sessions() as session:
        profile = await session.get_one(Profile, user_id)
        profile.constraints = {**profile.constraints, "work_authorizations": ["AR", "EU"]}
        await session.commit()

    saved = await _list(committed_sessions, user_id, "saved")

    assert [item.badges[0] for item in saved.items] == [OLDER_PROFILE_BADGE]
    assert saved.items[0].eligibility == "eligible"


async def test_a_job_its_source_closed_shows_only_its_title(committed_sessions: Sessions):
    user_id, (open_job, closed_job) = await _screened_jobs(committed_sessions, 2)
    await _decide(committed_sessions, user_id, open_job, "applied")
    await _decide(committed_sessions, user_id, closed_job, "applied")
    getonbrd = IndexedFakeSource(
        {"programming": [make_source_job("job-0", title="Role 0", **LATAM_BODY)]},
        refresh_days=1,
        max_unseen_hours=24,
    )  # two days later, Get on Board lists only "Role 0"

    applied = await _list(
        committed_sessions, user_id, "applied", [getonbrd], NOW + timedelta(days=2)
    )

    cards = {item.job_id: item for item in applied.items}
    closed = cards[str(closed_job)]
    assert (closed.title, closed.no_longer_listed, closed.decision) == ("Role 1", True, "applied")
    assert (closed.eligibility, closed.company, closed.apply_url, closed.quotes) == (
        None,
        "",
        "",
        [],
    )  # no posting data beyond the title
    assert cards[str(open_job)].eligibility == "eligible"
    assert "no_longer_listed=true" in applied.next_step_hint


async def test_saving_the_last_archived_card_does_not_lose_the_next_page(
    committed_sessions: Sessions,
):
    # Saving a card moves its decision to now; the cursor keeps where it was when shown.
    user_id, (a, b, c) = await _screened_jobs(committed_sessions, 3)
    for minutes, job_id in enumerate((c, b, a)):  # a archived last, so it comes first
        await _decide(
            committed_sessions, user_id, job_id, "archived", NOW + timedelta(minutes=minutes)
        )

    first = await _list(committed_sessions, user_id, "archived", limit=2)
    await _decide(
        committed_sessions, user_id, UUID(first.items[1].job_id), "saved", NOW + timedelta(hours=1)
    )
    rest = await _list(committed_sessions, user_id, "archived", limit=2, after=first.next_after)

    assert [item.job_id for item in first.items] == [str(a), str(b)]
    assert ([item.job_id for item in rest.items], rest.first_number) == ([str(c)], 3)
    assert "To bring one back, save it" in first.next_step_hint
