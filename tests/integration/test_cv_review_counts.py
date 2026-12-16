"""The general CV review on real data: counted over the user's verdicts on jobs they may apply
to, judged with today's profile or their last search's, without the ones they discarded and
never with another user's, and shown by `build_profile`."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.decisions.store import upsert_decision
from src.app.profile.cv_review import load_cv_review
from src.app.profile.store import load_judging_profile
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screening_hash import screening_hash
from src.config.settings import Settings
from src.core import clock
from src.db.models import Evidence, RunJob, SearchRun, User
from src.llm import use_backend
from src.models.atom_linking import AtomAnswer, AtomLinking
from src.models.requirement_split import AtomGroup, RequirementSplit
from src.tools.build_profile import build_profile_tool
from tests.factories import make_facts, make_requirement, make_restriction, queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.latam_llm import LATAM_BODY

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
Sessions = async_sessionmaker[AsyncSession]
FACTS = make_facts(
    restrictions=[make_restriction()], requirements=[make_requirement(text="Kubernetes")]
)
TOLD = "Deployed our services on Kubernetes at Nimbus"


async def _three_open_jobs(
    sessions: Sessions, extra: tuple[tuple[str, str, str, str], ...] = ()
) -> tuple[UUID, list[UUID], str]:
    """(user_id, job ids, the current screening hash): three jobs asking for Kubernetes, judged
    after the user told they used it (and the `extra` items: label, kind, name, quote)."""
    user_id, run_id = await queue_run(sessions, 3, lambda n: LATAM_BODY)
    async with sessions() as session:
        for label, kind, name, quote in extra:
            session.add(
                Evidence(
                    user_id=user_id,
                    label=label,
                    kind=kind,
                    name=name,
                    normalized_name=name.lower(),
                    quote=quote,
                    strength="detailed",
                    source="user",
                    content_hash=label,
                )
            )
        session.add(
            Evidence(
                user_id=user_id,
                label="E90",
                kind="skill",
                name="Kubernetes",
                normalized_name="kubernetes",
                quote=TOLD,
                strength="detailed",
                source="user",
                content_hash="told",
            )
        )
        await session.commit()
        judging = await load_judging_profile(session, user_id)
        job_ids = list(
            await session.scalars(
                select(RunJob.job_id).where(RunJob.run_id == run_id).order_by(RunJob.position)
            )
        )
    fake = FakeLLM()
    fake.script("job_extraction", FACTS, FACTS, FACTS)
    split = RequirementSplit(groups=[AtomGroup(key="r0", combinator="all", atoms=["Kubernetes"])])
    fake.script("requirement_split", split, split, split)
    fake.script("requirement_linking", AtomLinking(results=[AtomAnswer(atom_id="a1", links=[])]))
    current = screening_hash(judging)
    with use_backend(fake):
        await screen_round(
            sessions, run_id, user_id, judging, current, RoundLimits(30, 1, 10, 300, 0), NOW
        )
    return user_id, job_ids, current


async def test_a_discarded_job_is_not_counted(committed_sessions: Sessions):
    user_id, (_, _, discarded), _ = await _three_open_jobs(committed_sessions)
    async with committed_sessions() as session:
        await upsert_decision(
            session,
            user_id=user_id,
            job_id=discarded,
            status="discarded",
            reason="",
            eligibility_wrong=False,
            now=NOW,
        )
        await session.commit()

        review = await load_cv_review(session, user_id)

    assert [(r.kind, r.item, r.asked_in, r.open_jobs) for r in review] == [("told", "", 2, 2)]
    assert [(line.name, line.told, line.asked_in) for line in review[0].told] == [
        ("Kubernetes", TOLD, 2)
    ]


async def test_another_users_verdicts_are_never_counted(committed_sessions: Sessions):
    """The user never judged the second job; someone else did, with an identical profile."""
    user_id, (_, _, theirs), current = await _three_open_jobs(committed_sessions)
    async with committed_sessions() as session:
        await session.execute(
            delete(RunJob).where(RunJob.user_id == user_id, RunJob.job_id == theirs)
        )
        other = User(id=uuid4(), external_id="someone-else")
        run = SearchRun(
            id=uuid4(), user_id=other.id, kind="search", expires_at=NOW + timedelta(hours=1)
        )
        session.add_all([other, run])
        await session.flush()
        session.add(
            RunJob(
                run_id=run.id,
                job_id=theirs,
                user_id=other.id,
                position=1,
                status="done",
                eligibility="eligible",
                screening_hash=current,
                screened_at=NOW,
            )
        )
        await session.commit()

        review = await load_cv_review(session, user_id)

    assert [(r.asked_in, r.open_jobs, [line.name for line in r.told]) for r in review] == [
        (2, 2, ["Kubernetes"])
    ]


async def test_a_skill_told_after_the_search_still_counts_the_searchs_jobs(
    committed_sessions: Sessions,
):
    """Telling a skill changes the profile and nothing is judged again until the next search:
    counted over today's verdicts alone, the review would find no open job right when the user
    has just told what their CV lacks."""
    user_id, _, _ = await _three_open_jobs(committed_sessions)
    async with committed_sessions() as session:
        session.add(
            Evidence(
                user_id=user_id,
                label="E93",
                kind="skill",
                name="Git",
                normalized_name="git",
                quote="Git at Nimbus",
                strength="detailed",
                source="user",
                content_hash="git",
            )
        )
        await session.commit()

        review = await load_cv_review(session, user_id)

    assert [(r.asked_in, r.open_jobs) for r in review] == [(3, 3)]


async def test_build_profile_shows_the_review(committed_sessions: Sessions):
    user_id, _, _ = await _three_open_jobs(committed_sessions)

    async with committed_sessions() as session:
        with clock.freeze(NOW):
            result = await build_profile_tool(session, Settings.from_env_file(None), user_id)

    review = result.cv_review
    assert [(r.asked_in, r.open_jobs, [line.name for line in r.told]) for r in review] == [
        (3, 3, ["Kubernetes"])
    ]
    assert "cv_review" in result.next_step_hint


async def test_build_profile_puts_the_skills_open_jobs_ask_for_first_with_projects_and_about(
    committed_sessions: Sessions,
):
    """The skills the market rewards first (with how many open jobs ask), and everything the
    user told about themselves, so they never wonder whether it was kept."""
    extra = (
        ("E91", "project", "Checkout demo", "A checkout demo in React"),
        ("E92", "about", "About me", "Front-end developer who likes design systems."),
    )
    user_id, _, _ = await _three_open_jobs(committed_sessions, extra)

    async with committed_sessions() as session:
        with clock.freeze(NOW):
            result = await build_profile_tool(session, Settings.from_env_file(None), user_id)

    assert (result.top_skills[0].name, result.top_skills[0].asked_by_jobs) == ("Kubernetes", 3)
    assert ("E91", "Checkout demo") in [(line.label, line.name) for line in result.projects]
    assert result.about == "Front-end developer who likes design systems."
