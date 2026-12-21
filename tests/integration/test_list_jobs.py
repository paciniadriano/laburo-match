"""`list_jobs` after real screening: what the user can look at, what was left out, and why."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import load_judging_profile
from src.app.screening.screening_hash import screening_hash
from src.config.settings import Settings
from src.core import clock
from src.core.errors import InvalidInputError
from src.db.models import Job, Profile, RunJob, SearchRun, User
from src.llm import use_backend
from src.tools.list_jobs import list_jobs_tool
from src.tools.record_decision import record_decision_tool
from src.tools.screen_batch import screen_batch_tool
from tests.factories import queue_run
from tests.fakes.latam_llm import LATAM_BODY, LatamLLM

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)

Sessions = async_sessionmaker[AsyncSession]


async def _screened_run(sessions: Sessions, jobs: int) -> tuple[UUID, UUID]:
    """A screened run for the sample user: every job opens to Latin America, so all eligible."""
    user_id, run_id = await queue_run(sessions, jobs, lambda n: LATAM_BODY)
    with use_backend(LatamLLM()), clock.freeze(NOW):
        await screen_batch_tool(sessions, SETTINGS, user_id, str(run_id))
    return user_id, run_id


async def _list(sessions: Sessions, user_id: UUID, **arguments: object):
    async with sessions() as session:
        with clock.freeze(NOW):
            return await list_jobs_tool(session, [], SETTINGS, user_id, **arguments)  # pyright: ignore[reportArgumentType]


async def test_every_judged_job_can_be_listed_page_by_page(committed_sessions: Sessions):
    user_id, _ = await _screened_run(committed_sessions, 5)

    first = await _list(committed_sessions, user_id, limit=2)
    second = await _list(committed_sessions, user_id, limit=2, after=first.next_after)
    last = await _list(committed_sessions, user_id, limit=2, after=second.next_after)

    assert (first.total, len(first.items), first.has_more, first.first_number) == (5, 2, True, 1)
    assert f"after='{first.next_after}'" in first.next_step_hint
    assert (len(second.items), second.first_number) == (2, 3)
    assert (len(last.items), last.has_more, last.next_after, last.first_number) == (1, False, "", 5)
    assert "no more jobs to review" in last.next_step_hint
    listed = [item.job_id for page in (first, second, last) for item in page.items]
    assert len(set(listed)) == 5  # every job once, none skipped
    assert all(item.eligibility == "eligible" and item.apply_url for item in first.items)
    assert first.items[0].source == "Get on Board"  # attribution the source requires
    assert "not legal advice" in first.disclaimer


async def test_a_job_past_the_max_age_is_no_longer_listed(committed_sessions: Sessions):
    # Someone who searches every day lists for months: a job judged on day one ages like any
    # other, by the same rule the search prefilter applies.
    user_id, run_id = await _screened_run(committed_sessions, 2)
    async with committed_sessions() as session:
        old_id = await session.scalar(
            select(RunJob.job_id).where(RunJob.run_id == run_id, RunJob.position == 1)
        )
        await session.execute(
            update(Job).where(Job.id == old_id).values(posted_at=NOW - timedelta(days=365))
        )
        await session.commit()

    result = await _list(committed_sessions, user_id)

    assert result.total == 1
    assert [item.job_id for item in result.items] != [str(old_id)]


async def test_what_the_prefilter_left_out_is_listed_apart_with_its_reason(
    committed_sessions: Sessions,
):
    user_id, run_id = await _screened_run(committed_sessions, 3)
    async with committed_sessions() as session:
        await session.execute(
            update(RunJob)
            .where(RunJob.run_id == run_id, RunJob.position == 1)
            .values(prefilter_reason="office_abroad", eligibility=None)
        )
        await session.commit()

    kept = await _list(committed_sessions, user_id)
    left_out = await _list(committed_sessions, user_id, status="filtered")

    assert kept.total == 2
    assert [(i.eligibility, i.reason) for i in left_out.items] == [
        ("filtered", "Hybrid or on-site, and every office is in another country.")
    ]


async def _change_profile(sessions: Sessions, user_id: UUID) -> None:
    async with sessions() as session:
        profile = await session.get_one(Profile, user_id)
        profile.constraints = {**profile.constraints, "work_authorizations": ["AR", "EU"]}
        await session.commit()


async def test_verdicts_from_an_older_profile_are_hidden_and_the_host_searches_without_asking(
    committed_sessions: Sessions,
):
    # A profile change re-judges nothing by itself: the jobs are judged again when the user asks
    # to see them, so the host searches at once instead of offering to.
    user_id, _ = await _screened_run(committed_sessions, 2)
    await _change_profile(committed_sessions, user_id)

    listed = await _list(committed_sessions, user_id)

    assert (listed.total, listed.items) == (0, [])
    hint = listed.next_step_hint
    assert "profile changed after their last search" in hint
    assert "do not ask" in hint
    assert "call search_jobs, then screen_batch until every job is analyzed" in hint


async def test_after_a_search_with_the_current_profile_old_verdicts_it_did_not_bring_go_unsaid(
    committed_sessions: Sessions,
):
    # Found in the demo: 57 verdicts of dropped roles, closed and pasted jobs were announced as
    # "judged with your previous profile" after every search, since no search brings them back.
    user_id, _ = await _screened_run(committed_sessions, 2)
    await _change_profile(committed_sessions, user_id)
    async with committed_sessions() as session:
        current = screening_hash(await load_judging_profile(session, user_id))
        job_id = await session.scalar(select(Job.id).where(Job.external_id == "job-0"))
        later = SearchRun(
            id=uuid4(), user_id=user_id, kind="search", expires_at=NOW + timedelta(hours=24)
        )
        session.add(later)
        await session.flush()
        session.add(
            RunJob(
                run_id=later.id,
                job_id=job_id,
                user_id=user_id,
                position=1,
                status="done",
                prefilter_reason="excluded_keyword",
                screened_at=NOW,
                screening_hash=current,
            )
        )
        await session.commit()

    listed = await _list(committed_sessions, user_id)

    assert listed.total == 0  # job-1 still carries the old verdict, and stays hidden
    assert "profile changed" not in listed.next_step_hint


async def test_a_page_never_exceeds_the_limit_the_host_can_take(committed_sessions: Sessions):
    user_id, _ = await _screened_run(committed_sessions, 3)

    assert len((await _list(committed_sessions, user_id, limit=10_000)).items) == 3
    assert len((await _list(committed_sessions, user_id, limit=0)).items) == 1
    with pytest.raises(InvalidInputError, match="next_after"):
        await _list(committed_sessions, user_id, after="not-a-cursor")


async def test_another_users_jobs_are_never_listed(committed_sessions: Sessions):
    await _screened_run(committed_sessions, 3)
    async with committed_sessions() as session:
        friend = User(external_id="friend")
        session.add(friend)
        await session.flush()
        session.add(Profile(user_id=friend.id, is_complete=True, constraints={"country": "AR"}))
        await session.commit()

    listed = await _list(committed_sessions, friend.id)

    assert (listed.total, listed.items) == (0, [])


async def test_the_list_puts_titles_closest_to_the_profile_roles_first(
    committed_sessions: Sessions,
):
    user_id, run_id = await _screened_run(committed_sessions, 2)
    async with committed_sessions() as session:
        rows = (await session.scalars(select(RunJob).where(RunJob.run_id == run_id))).all()
        titles = {1: "Desarrollador Oracle", 2: "Frontend Engineer"}  # the profile wants Frontend
        for row in rows:
            await session.execute(
                update(Job).where(Job.id == row.job_id).values(title=titles[row.position])
            )
        await session.commit()

    listed = await _list(committed_sessions, user_id)

    assert [item.title for item in listed.items] == ["Frontend Engineer", "Desarrollador Oracle"]


async def test_new_marks_what_the_latest_search_with_new_jobs_brought_and_survives_a_rejudge(
    committed_sessions: Sessions,
):
    """Monday's first search marks nothing (everything would be new). Tuesday brings jobs 2 and
    3. Wednesday judges all four again, as after the user answers the questions, and must not
    take the mark away from jobs the user has not seen yet."""
    user_id, _ = await _screened_run(committed_sessions, 2)
    monday = await _list(committed_sessions, user_id)
    await _screened_run(committed_sessions, 4)
    tuesday = await _list(committed_sessions, user_id)
    await _screened_run(committed_sessions, 4)
    wednesday = await _list(committed_sessions, user_id)

    assert monday.new_total == 0 and not any(card.new for card in monday.items)
    for listed in (tuesday, wednesday):
        assert listed.new_total == 2
        assert sorted(card.title for card in listed.items if card.new) == ["Role 2", "Role 3"]
    assert "2 are new" in wednesday.next_step_hint


async def _decide(sessions: Sessions, user_id: UUID, job_ids: list[str], status: str) -> None:
    async with sessions() as session:
        with clock.freeze(NOW):
            await record_decision_tool(session, user_id, job_ids, status)  # pyright: ignore[reportArgumentType]
        await session.commit()


async def test_deciding_on_cards_of_a_page_never_skips_a_job_of_the_next(
    committed_sessions: Sessions,
):
    # With an offset, the two decided jobs left the list and "skip 2" skipped two never shown.
    user_id, _ = await _screened_run(committed_sessions, 6)
    first = await _list(committed_sessions, user_id, limit=2)
    second = await _list(committed_sessions, user_id, limit=2, after=first.next_after)
    await _decide(committed_sessions, user_id, [first.items[0].job_id], "saved")
    await _decide(committed_sessions, user_id, [first.items[1].job_id], "archived")

    again = await _list(committed_sessions, user_id, limit=2, after=first.next_after)

    assert [item.job_id for item in again.items] == [item.job_id for item in second.items]
    assert again.first_number == 3  # the numbers go on whatever was decided


async def test_the_page_asks_which_to_save_and_the_end_counts_the_decided_lists(
    committed_sessions: Sessions,
):
    user_id, _ = await _screened_run(committed_sessions, 3)
    first = await _list(committed_sessions, user_id, limit=2)
    await _decide(committed_sessions, user_id, [first.items[0].job_id], "saved")
    await _decide(committed_sessions, user_id, [first.items[1].job_id], "archived")

    last = await _list(committed_sessions, user_id, limit=2, after=first.next_after)
    empty = await _list(committed_sessions, user_id)
    await _decide(committed_sessions, user_id, [last.items[0].job_id], "archived")
    none_left = await _list(committed_sessions, user_id)

    assert "Which ones do you save? I archive the rest and show you the next" in (
        first.next_step_hint
    )
    assert "only when the user says which ones they save" in first.next_step_hint
    # 28 cards came in one message: the next page waits for the answer (2026-12-20).
    assert "Show only this page, then STOP until they answer" in first.next_step_hint
    # Pages shown with no decision in between are decided together (block M).
    assert "every other card you showed since they last decided" in first.next_step_hint
    assert "and show you the next" not in last.next_step_hint  # nothing after it
    assert "1 saved and 1 archived" in last.next_step_hint
    assert len(empty.items) == 1  # the one left undecided comes back first
    assert none_left.items == [] and "1 saved and 2 archived" in none_left.next_step_hint


async def test_a_cursor_of_another_list_is_refused(committed_sessions: Sessions):
    user_id, _ = await _screened_run(committed_sessions, 3)
    jobs = (await _list(committed_sessions, user_id)).items
    await _decide(committed_sessions, user_id, [job.job_id for job in jobs[:2]], "saved")
    saved = await _list(committed_sessions, user_id, status="saved", limit=1)

    with pytest.raises(InvalidInputError):
        await _list(committed_sessions, user_id, after=saved.next_after)
