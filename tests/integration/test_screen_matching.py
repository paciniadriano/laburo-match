"""Matching inside a screening round: band, seniority, counts and gaps saved on `run_jobs`.

The model is a strict `FakeLLM`: any call not scripted fails, so "this job was not matched" and
"this atom was not linked again" are checked by omission. One worker keeps the calls in order.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.app.profile.store import load_judging_profile
from src.app.screening.cards import job_card
from src.app.screening.report import build_screen_result
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screen import ScreenStats
from src.db.models import Job, Profile, RunJob, SearchRun
from src.llm import use_backend
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.job_facts import Flag
from src.models.requirement_split import AtomGroup, RequirementSplit
from tests.factories import make_facts, make_requirement, make_restriction, queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.latam_llm import LATAM_BODY

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
Sessions = async_sessionmaker[AsyncSession]

# Asks for React (the sample CV shows it in use since 2019: E5), Kubernetes (absent) and a
# soft skill, which is never scored; and an intern, which every user with a level is above.
OPEN_JOB = make_facts(
    restrictions=[make_restriction()],
    requirements=[
        make_requirement(text="React", min_years=3),
        make_requirement(text="Kubernetes"),
        make_requirement(text="Teamwork", type="soft"),
    ],
    seniority=["intern"],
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


async def _round(sessions: Sessions, user_id: UUID, run_id: UUID) -> ScreenStats:
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
    limits = RoundLimits(30, workers=1, max_jobs=100, stale_after_seconds=300, extraction_seconds=0)
    return await screen_round(sessions, run_id, user_id, judging, "judged", limits, NOW)


async def _rows(sessions: Sessions, run_id: UUID) -> list[RunJob]:
    async with sessions() as session:
        return list(await session.scalars(select(RunJob).where(RunJob.run_id == run_id)))


async def test_an_open_job_gets_its_band_counts_seniority_and_gaps(committed_sessions: Sessions):
    user_id, run_id = await queue_run(committed_sessions, 1, lambda n: LATAM_BODY)
    fake = FakeLLM()
    fake.script("job_extraction", OPEN_JOB)
    fake.script("requirement_split", SPLIT)
    fake.script("requirement_linking", LINKS)

    with use_backend(fake):
        stats = await _round(committed_sessions, user_id, run_id)

    [row] = await _rows(committed_sessions, run_id)
    assert row.eligibility == "eligible"
    # React met (required, 2) + Kubernetes missing (required, 2) = 2 of 4, under the Medium
    # cut: low; the soft skill does not count.
    assert (row.fit_band, row.requirements_met, row.requirements_scored) == ("low", 1, 2)
    assert row.seniority_fit == "over"
    assert [(gap["text"], gap["level"], gap["required"]) for gap in row.gaps] == [
        ("Kubernetes", "missing", "required")
    ]
    assert row.gaps[0]["missing"] == ["Kubernetes"]  # the part a review question can ask about
    assert stats.llm_calls == 3  # extraction, split, linking


async def test_a_second_job_asking_the_same_atoms_is_not_linked_again(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    fake = FakeLLM()
    fake.script("job_extraction", OPEN_JOB, OPEN_JOB)
    fake.script("requirement_split", SPLIT, SPLIT)  # the split is per job
    fake.script("requirement_linking", LINKS)  # the links are per user: one call for both

    with use_backend(fake):
        stats = await _round(committed_sessions, user_id, run_id)

    rows = await _rows(committed_sessions, run_id)
    assert [row.fit_band for row in rows] == ["low", "low"]
    assert len(fake.calls_for("requirement_linking")) == 1
    assert stats.llm_calls == 5
    # Who resolved the 6 requirements: the soft skills in code, the 4 parts to link twice, the
    # second job's 2 from the link cache (the report's "code or cache" share).
    assert (stats.requirements, stats.requirements_by_code) == (6, 2)
    assert (stats.atoms_linked, stats.atoms_asked) == (4, 2)


async def test_a_part_missing_in_two_open_jobs_is_asked_once_at_the_review(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 2, lambda n: LATAM_BODY)
    fake = FakeLLM()
    fake.script("job_extraction", OPEN_JOB, OPEN_JOB)
    fake.script("requirement_split", SPLIT, SPLIT)
    fake.script("requirement_linking", LINKS)

    with use_backend(fake):
        await _round(committed_sessions, user_id, run_id)
    async with committed_sessions() as session:
        result = await build_screen_result(session, run_id, user_id, "judged")

    assert [(gap.item, gap.asked_in) for gap in result.common_gaps] == [("Kubernetes", 2)]
    assert "common_gaps" in result.next_step_hint


async def test_a_part_common_in_a_small_search_but_rare_among_the_open_jobs_is_not_asked(
    committed_sessions: Sessions,
):
    """Two new jobs both ask for Kubernetes, but the user has 11 other open jobs from an earlier
    search that do not: 2 of 13 is under a fifth, so the question is not worth asking."""
    user_id, run_id = await queue_run(committed_sessions, 13, lambda n: LATAM_BODY)
    await _judged_earlier(committed_sessions, user_id, run_id, jobs=11)
    fake = FakeLLM()
    fake.script("job_extraction", OPEN_JOB, OPEN_JOB)
    fake.script("requirement_split", SPLIT, SPLIT)
    fake.script("requirement_linking", LINKS)

    with use_backend(fake):
        await _round(committed_sessions, user_id, run_id)
    async with committed_sessions() as session:
        result = await build_screen_result(session, run_id, user_id, "judged")

    assert result.processed == 2 and result.eligible_total == 2  # the totals are this search's
    assert result.common_gaps == []


async def test_a_job_that_requires_an_avoided_technology_is_judged_and_left_out(
    committed_sessions: Sessions,
):
    user_id, run_id = await queue_run(committed_sessions, 1, lambda n: LATAM_BODY)
    async with committed_sessions() as session:
        profile = await session.get_one(Profile, user_id)
        profile.preferences = {**profile.preferences, "avoided_stack": ["Java"]}
        await session.commit()
    fake = FakeLLM()
    fake.script(
        "job_extraction",
        make_facts(
            restrictions=[make_restriction()],
            requirements=[make_requirement(text="Java and Spring Boot")],
        ),
    )
    fake.script(
        "requirement_split",
        RequirementSplit(
            groups=[AtomGroup(key="r0", combinator="all", atoms=["Java", "Spring Boot"])]
        ),
    )
    fake.script(
        "requirement_linking",
        AtomLinking(
            results=[AtomAnswer(atom_id="a1", links=[]), AtomAnswer(atom_id="a2", links=[])]
        ),
    )

    with use_backend(fake):
        await _round(committed_sessions, user_id, run_id)
    async with committed_sessions() as session:
        result = await build_screen_result(session, run_id, user_id, "judged")
    (row,) = await _rows(committed_sessions, run_id)

    assert (row.prefilter_reason, row.prefilter_detail) == ("avoided_stack", "Java")
    assert (row.eligibility, row.fit_band) == ("eligible", "low")  # judged all the same
    assert result.processed == 1 and result.eligible_total == 0
    assert result.discarded == {"avoided_stack": 1}
    assert result.common_gaps == []  # a job left out is not one of the user's open jobs


async def _judged_earlier(sessions: Sessions, user_id: UUID, run_id: UUID, jobs: int) -> None:
    """Move the run's first `jobs` jobs to an earlier search that found them open, no gaps."""
    async with sessions() as session:
        earlier = SearchRun(id=uuid4(), user_id=user_id, kind="search", expires_at=NOW)
        session.add(earlier)
        await session.flush()
        rows = list(
            await session.scalars(
                select(RunJob).where(RunJob.run_id == run_id).order_by(RunJob.position)
            )
        )
        for row in rows[:jobs]:
            await session.delete(row)
            session.add(
                RunJob(
                    run_id=earlier.id,
                    job_id=row.job_id,
                    user_id=user_id,
                    position=row.position,
                    status="done",
                    eligibility="eligible",
                    screening_hash="judged",
                    screened_at=NOW,
                    gaps=[],
                )
            )
        await session.commit()


async def test_a_job_the_user_cannot_apply_to_is_not_matched(committed_sessions: Sessions):
    us_only = {"body": "[description]\nRemote, US residents only. Build user interfaces."}
    user_id, run_id = await queue_run(committed_sessions, 1, lambda n: us_only)
    fake = FakeLLM()
    restriction = make_restriction(
        quotes=["Remote, US residents only"], places=["United States"], place_scope="countries"
    )
    # Unscripted split or linking calls would fail the round's job.
    fake.script("job_extraction", OPEN_JOB.model_copy(update={"restrictions": [restriction]}))

    with use_backend(fake):
        stats = await _round(committed_sessions, user_id, run_id)

    [row] = await _rows(committed_sessions, run_id)
    assert (row.status, row.eligibility) == ("done", "not_eligible")
    assert (row.fit_band, row.seniority_fit, row.gaps, row.requirements_scored) == (
        None,
        None,
        [],
        0,
    )
    assert stats.llm_calls == 1


async def test_the_card_shows_band_summary_and_badges(committed_sessions: Sessions):
    for_a_client = {"body": "[description]\nRemote within Latin America. For a bank, our client."}
    user_id, run_id = await queue_run(committed_sessions, 1, lambda n: for_a_client)
    fake = FakeLLM()
    flag = Flag(kind="works_for_client", quote="For a bank, our client.")
    fake.script("job_extraction", OPEN_JOB.model_copy(update={"flags": [flag]}))
    fake.script("requirement_split", SPLIT)
    fake.script("requirement_linking", LINKS)

    with use_backend(fake):
        await _round(committed_sessions, user_id, run_id)
    async with committed_sessions() as session:
        run_job = await session.scalar(select(RunJob).where(RunJob.run_id == run_id))
        assert run_job is not None
        card = job_card(run_job, await session.get_one(Job, run_job.job_id))

    assert (card.fit_band, card.fit_summary) == (
        "low",
        "Meets 1 of 2 requirements; missing: Kubernetes",  # named by its part
    )
    # The extraction's "works for a client" flag is no longer shown (user decision, phase 5).
    assert card.badges[-1] == "Asks for a lower seniority than yours"
    assert not any(badge.startswith("Works for a client") for badge in card.badges)


class ConnectionCountingLLM(FakeLLM):
    """Records how many database connections are taken at the moment of each model call."""

    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__()
        self.taken = 0
        self.taken_during_calls: list[int] = []
        event.listen(engine.sync_engine, "checkout", lambda *_: self._count(+1))
        event.listen(engine.sync_engine, "checkin", lambda *_: self._count(-1))

    def _count(self, change: int) -> None:
        self.taken += change

    async def complete(self, **kwargs):  # type: ignore[override]
        self.taken_during_calls.append(self.taken)
        return await super().complete(**kwargs)


async def test_no_connection_is_held_while_the_model_answers(
    committed_sessions: Sessions, engine: AsyncEngine
):
    """A model call takes seconds; a connection held meanwhile is one fewer for every other
    worker and user, and an idle transaction Postgres keeps open for nothing."""
    user_id, run_id = await queue_run(committed_sessions, 1, lambda n: LATAM_BODY)
    fake = ConnectionCountingLLM(engine)
    fake.script("job_extraction", OPEN_JOB)
    fake.script("requirement_split", SPLIT)
    fake.script("requirement_linking", LINKS)

    with use_backend(fake):
        await _round(committed_sessions, user_id, run_id)

    [row] = await _rows(committed_sessions, run_id)
    assert row.status == "done"
    assert fake.taken_during_calls == [0, 0, 0]  # extraction, split, linking
