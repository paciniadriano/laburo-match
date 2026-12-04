"""`explain_match` from end to end: the table behind a card, recomputed without new LLM calls.

The default model is the strict `FakeLLM`: an explanation that called the model would fail.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import load_judging_profile
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screening_hash import screening_hash
from src.config.settings import Settings
from src.core import clock
from src.core.errors import JobNoLongerListedError
from src.db.models import RunJob
from src.llm import use_backend
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.job_facts import JobFacts
from src.models.requirement_split import AtomGroup, RequirementSplit
from src.sources.base import JobSource
from src.tools.explain_match import explain_match_tool
from tests.factories import make_facts, make_requirement, make_restriction, queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.fake_source import IndexedFakeSource
from tests.fakes.latam_llm import LATAM_BODY

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)  # when `queue_run` stores the jobs
SETTINGS = Settings.from_env_file(None)
Sessions = async_sessionmaker[AsyncSession]

# React: the sample CV shows it in use since 2019 (E5, "React"); Kubernetes: absent; a soft
# skill, never scored. Nothing says where the office is or which seniority.
OPEN_JOB = make_facts(
    restrictions=[make_restriction()],
    requirements=[
        make_requirement(text="React", min_years=3),
        make_requirement(text="Kubernetes"),
        make_requirement(text="Teamwork", type="soft", required="unspecified"),
    ],
)
SPLIT = RequirementSplit(
    groups=[
        AtomGroup(key="r0", combinator="all", atoms=["React"]),
        AtomGroup(key="r1", combinator="all", atoms=["Kubernetes"]),
    ]
)
LINKS = AtomLinking(
    results=[
        # React (E5) and the front-end job built with it (E1, since 2022-03): the years come
        # from the job, never from the skill.
        AtomAnswer(
            atom_id="a1",
            links=[
                EvidenceLink(evidence_id="E5", relation="direct"),
                EvidenceLink(evidence_id="E1", relation="direct"),
            ],
        ),
        AtomAnswer(atom_id="a2", links=[]),
    ]
)


async def _judged_job(sessions: Sessions, facts: JobFacts) -> tuple[UUID, UUID]:
    """(user_id, job_id) of one job judged with the current profile."""
    user_id, run_id = await queue_run(sessions, 1, lambda n: LATAM_BODY)
    fake = FakeLLM()
    fake.script("job_extraction", facts)
    if facts is OPEN_JOB:
        fake.script("requirement_split", SPLIT)
        fake.script("requirement_linking", LINKS)
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
        job_id = await session.scalar(select(RunJob.job_id).where(RunJob.run_id == run_id))
    assert job_id is not None
    with use_backend(fake):
        await screen_round(
            sessions,
            run_id,
            user_id,
            judging,
            screening_hash(judging),
            RoundLimits(30, 1, 10, 300, 0),
            NOW,
        )
    return user_id, job_id


async def _explain(
    sessions: Sessions, user_id: UUID, job_id: UUID, sources: list[JobSource], at: datetime = NOW
):  # type: ignore[no-untyped-def]
    with clock.freeze(at):
        return await explain_match_tool(sessions, sources, SETTINGS, user_id, str(job_id))


async def test_the_table_behind_a_card_costs_no_llm_call(committed_sessions: Sessions):
    user_id, job_id = await _judged_job(committed_sessions, OPEN_JOB)

    result = await _explain(committed_sessions, user_id, job_id, [])  # strict FakeLLM

    assert result.eligibility == "eligible" and result.fit_band == "low"
    assert result.verdict == (
        "You may apply; low fit. Meets 1 of 2 requirements; missing: Kubernetes (required)."
    )
    react, kubernetes, teamwork = result.requirements
    assert (react.level, react.evidence, react.why) == (
        "met",
        ["React", "Senior Frontend Engineer at Nimbus Logistics"],
        "Enough years in the jobs where you used it",
    )
    assert react.years.endswith("of 3 years")
    assert (kubernetes.level, kubernetes.why) == ("missing", "Not in your profile")
    assert (teamwork.level, teamwork.necessity) == ("not_assessable", "unspecified")
    assert result.not_stated == ["The seniority it is for"]
    assert result.quotes == ["Remote within Latin America"]
    assert result.disclaimer


async def test_a_job_the_user_cannot_apply_to_has_its_reason_but_no_table(
    committed_sessions: Sessions,
):
    us_only = make_restriction(
        quotes=["Remote within Latin America"], places=["United States"], place_scope="countries"
    )
    user_id, job_id = await _judged_job(
        committed_sessions, OPEN_JOB.model_copy(update={"restrictions": [us_only]})
    )

    result = await _explain(committed_sessions, user_id, job_id, [])

    assert result.eligibility == "not_eligible"
    assert result.verdict.startswith("You cannot apply from where you are")
    assert result.requirements == []  # it was never matched


async def test_a_job_its_source_no_longer_lists_is_not_shown_or_judged(
    committed_sessions: Sessions,
):
    """Two days later Get on Board no longer returns it: its terms forbid showing it."""
    user_id, job_id = await _judged_job(committed_sessions, OPEN_JOB)
    getonbrd = IndexedFakeSource({"programming": []}, refresh_days=1, max_unseen_hours=24)

    with pytest.raises(JobNoLongerListedError):
        await _explain(committed_sessions, user_id, job_id, [getonbrd], NOW + timedelta(days=2))
