"""`list_jobs` with decisions: every job is in one list, and a decision list is the user's own
record, kept whatever the job's age, the profile it was judged with or the source closing it;
asked for after a profile change, it is judged again with today's profile before it is shown."""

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


async def test_a_decision_list_shows_the_best_fit_first_however_old_the_job_is(
    committed_sessions: Sessions,
):
    # The date of a decision is not on the card: what a decision list is asked is which job to
    # apply to, as in the list to review.
    user_id, (best, other) = await _screened_jobs(committed_sessions, 2)
    await _decide(committed_sessions, user_id, best, "saved", NOW)
    await _decide(committed_sessions, user_id, other, "saved", NOW + timedelta(hours=1))
    async with committed_sessions() as session:  # far past the profile's maximum age
        await session.execute(
            update(Job).where(Job.id == best).values(posted_at=NOW - timedelta(days=365))
        )
        for job_id, band in ((best, "high"), (other, "low")):
            await session.execute(
                update(RunJob).where(RunJob.job_id == job_id).values(fit_band=band)
            )
        await session.commit()

    saved = await _list(committed_sessions, user_id, "saved")

    assert [item.job_id for item in saved.items] == [str(best), str(other)]
    assert saved.total == 2


async def _change_profile(sessions: Sessions, user_id: UUID) -> None:
    async with sessions() as session:
        profile = await session.get_one(Profile, user_id)
        profile.constraints = {**profile.constraints, "work_authorizations": ["AR", "EU"]}
        await session.commit()


async def _screen(sessions: Sessions, user_id: UUID, run_id: str, at: datetime = NOW):
    with use_backend(LatamLLM()), clock.freeze(at):
        return await screen_batch_tool(sessions, SETTINGS, user_id, run_id)


async def test_a_decision_list_judged_with_an_older_profile_is_judged_again_when_asked(
    committed_sessions: Sessions,
):
    user_id, (job_id,) = await _screened_jobs(committed_sessions, 1)
    await _decide(committed_sessions, user_id, job_id, "saved")
    await _change_profile(committed_sessions, user_id)

    later = NOW + timedelta(hours=1)  # the profile changed after the first verdict
    first = await _list(committed_sessions, user_id, "saved", at=later)
    assert first.items == [] and first.run_id  # no cards yet: the host analyzes them first
    assert f"run_id='{first.run_id}'" in first.next_step_hint

    screened = await _screen(committed_sessions, user_id, first.run_id, later)
    assert (screened.status, screened.processed, screened.remaining) == ("done", 1, 0)
    assert "list_jobs with status='saved'" in screened.next_step_hint
    assert screened.list_status == "saved"
    assert not (screened.common_gaps or screened.profile_questions or screened.eligible_total)

    saved = await _list(committed_sessions, user_id, "saved", at=later)
    assert saved.run_id == ""
    assert [item.job_id for item in saved.items] == [str(job_id)]
    assert OLDER_PROFILE_BADGE not in saved.items[0].badges


async def test_only_the_list_asked_for_is_judged_again(committed_sessions: Sessions):
    user_id, (saved_job, archived_job) = await _screened_jobs(committed_sessions, 2)
    await _decide(committed_sessions, user_id, saved_job, "saved")
    await _decide(committed_sessions, user_id, archived_job, "archived")
    await _change_profile(committed_sessions, user_id)

    first = await _list(committed_sessions, user_id, "saved")

    async with committed_sessions() as session:
        queued = await session.scalars(
            select(RunJob.job_id).where(RunJob.run_id == UUID(first.run_id))
        )
        assert list(queued) == [saved_job]


async def test_a_run_the_host_left_unfinished_is_handed_out_again(committed_sessions: Sessions):
    user_id, (job_id,) = await _screened_jobs(committed_sessions, 1)
    await _decide(committed_sessions, user_id, job_id, "archived")
    await _change_profile(committed_sessions, user_id)

    first = await _list(committed_sessions, user_id, "archived")
    again = await _list(committed_sessions, user_id, "archived")

    assert again.run_id == first.run_id


async def test_a_job_that_could_not_be_judged_keeps_its_badge_and_starts_no_other_run(
    committed_sessions: Sessions,
):
    # A second run would fail the same way and send the host round in a loop.
    user_id, (job_id,) = await _screened_jobs(committed_sessions, 1)
    await _decide(committed_sessions, user_id, job_id, "applied")
    await _change_profile(committed_sessions, user_id)
    first = await _list(committed_sessions, user_id, "applied")
    async with committed_sessions() as session:
        await session.execute(
            update(RunJob)
            .where(RunJob.run_id == UUID(first.run_id))
            .values(status="failed", attempts=2)
        )
        await session.commit()

    applied = await _list(committed_sessions, user_id, "applied")

    assert applied.run_id == ""
    assert [item.badges[0] for item in applied.items] == [OLDER_PROFILE_BADGE]
    assert applied.items[0].eligibility == "eligible"


async def test_a_job_its_source_closed_shows_only_its_title(committed_sessions: Sessions):
    user_id, (open_job, closed_job) = await _screened_jobs(committed_sessions, 2)
    await _decide(committed_sessions, user_id, open_job, "applied")
    await _decide(committed_sessions, user_id, closed_job, "applied")
    getonbrd = IndexedFakeSource(
        {"programming": [make_source_job("job-0", title="Role 0", **LATAM_BODY)]},
        refresh_days=1,
        max_unseen_hours=24,
    )  # two days later, Get on Board lists only "Role 0"
    async with committed_sessions() as session:  # its old verdict would put it first
        for job_id, band in ((closed_job, "high"), (open_job, "low")):
            await session.execute(
                update(RunJob).where(RunJob.job_id == job_id).values(fit_band=band)
            )
        await session.commit()

    applied = await _list(
        committed_sessions, user_id, "applied", [getonbrd], NOW + timedelta(days=2)
    )

    assert [item.job_id for item in applied.items] == [str(open_job), str(closed_job)]  # last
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


async def test_saving_an_archived_card_does_not_lose_the_next_page(
    committed_sessions: Sessions,
):
    # The cards that are left move up when one is saved; the cursor keeps where the page ended.
    user_id, (a, b, c) = await _screened_jobs(committed_sessions, 3)
    for job_id in (a, b, c):
        await _decide(committed_sessions, user_id, job_id, "archived")

    first = await _list(committed_sessions, user_id, "archived", limit=2)
    await _decide(
        committed_sessions, user_id, UUID(first.items[1].job_id), "saved", NOW + timedelta(hours=1)
    )
    rest = await _list(committed_sessions, user_id, "archived", limit=2, after=first.next_after)

    shown = [item.job_id for item in first.items]
    assert len(shown) == 2
    assert len({*shown, *(item.job_id for item in rest.items)}) == 3  # none lost, none twice
    assert rest.first_number == 3 and len(rest.items) == 1
    assert "To bring one back, save it" in first.next_step_hint
