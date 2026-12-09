"""The general CV review on real data: counted over the user's current verdicts on jobs they may
apply to, without the ones they discarded and never with another user's, and shown by
`build_profile`."""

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
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.requirement_split import AtomGroup, RequirementSplit
from src.tools.build_profile import build_profile_tool
from tests.factories import make_facts, make_requirement, make_restriction, queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.latam_llm import LATAM_BODY

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
Sessions = async_sessionmaker[AsyncSession]
TOLD = "Deployed our services on Kubernetes at Nimbus"


async def _two_open_jobs(
    sessions: Sessions, atom: str = "Kubernetes", linked: bool = False
) -> tuple[UUID, list[UUID], str]:
    """(user_id, job ids, the current screening hash): two jobs asking for `atom` (Kubernetes),
    judged after the user told they used Kubernetes; `linked` links the atom to it."""
    user_id, run_id = await queue_run(sessions, 2, lambda n: LATAM_BODY)
    async with sessions() as session:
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
    facts = make_facts(
        restrictions=[make_restriction()], requirements=[make_requirement(text=atom)]
    )
    fake.script("job_extraction", facts, facts)
    split = RequirementSplit(groups=[AtomGroup(key="r0", combinator="all", atoms=[atom])])
    fake.script("requirement_split", split, split)
    links = [EvidenceLink(evidence_id="E90", relation="direct")] if linked else []
    fake.script("requirement_linking", AtomLinking(results=[AtomAnswer(atom_id="a1", links=links)]))
    current = screening_hash(judging)
    with use_backend(fake):
        await screen_round(
            sessions, run_id, user_id, judging, current, RoundLimits(30, 1, 10, 300, 0), NOW
        )
    return user_id, job_ids, current


async def test_a_discarded_job_is_not_counted(committed_sessions: Sessions):
    user_id, (_, discarded), _ = await _two_open_jobs(committed_sessions)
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

    assert [(r.kind, r.item, r.asked_in, r.open_jobs, r.told) for r in review] == [
        ("told_missing", "Kubernetes", 1, 1, TOLD)
    ]


async def test_another_users_verdicts_are_never_counted(committed_sessions: Sessions):
    """The user never judged the second job; someone else did, with an identical profile."""
    user_id, (_, theirs), current = await _two_open_jobs(committed_sessions)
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

    assert [(r.item, r.asked_in, r.open_jobs) for r in review] == [("Kubernetes", 1, 1)]


async def test_build_profile_shows_the_review(committed_sessions: Sessions):
    user_id, _, _ = await _two_open_jobs(committed_sessions)

    async with committed_sessions() as session:
        with clock.freeze(NOW):
            result = await build_profile_tool(session, Settings.from_env_file(None), user_id)

    assert [(r.item, r.asked_in, r.open_jobs) for r in result.cv_review] == [("Kubernetes", 2, 2)]
    assert "cv_review" in result.next_step_hint


async def test_a_term_both_postings_write_and_the_cv_never_does_is_suggested(
    committed_sessions: Sessions,
):
    """The postings write "user interfaces", which the user meets (linked to their Kubernetes
    item, for the test) and which the CV, absent here, never writes."""
    user_id, _, _ = await _two_open_jobs(committed_sessions, "user interfaces", linked=True)

    async with committed_sessions() as session:
        review = await load_cv_review(session, user_id)

    assert [(r.kind, r.item, r.asked_in, r.open_jobs) for r in review] == [
        ("unnamed", "user interfaces", 2, 2)
    ]
