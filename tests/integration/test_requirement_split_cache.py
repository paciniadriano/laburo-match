"""The split is computed once per stored extraction and shared: later screenings cost 0 calls."""

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.extraction import Extracted, extract_job_facts
from src.app.jobs.store import upsert_shared_jobs
from src.app.matching.split import split_requirements
from src.db.models import Job, JobExtraction
from src.models.requirement_split import AtomGroup, RequirementSplit
from tests.factories import make_facts, make_requirement, make_source_job
from tests.fakes.fake_llm import FakeLLM

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

FACTS = make_facts(
    requirements=[
        make_requirement(text="React or Vue"),
        make_requirement(text="English", type="language", language="en", cefr="B2"),
    ]
)
REACT_OR_VUE = RequirementSplit(
    groups=[AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"])]
)


async def _extracted_job(
    session: AsyncSession, fake_llm: FakeLLM, body: str = "[description]\nReact or Vue."
) -> tuple[Job, Extracted]:
    (candidate,) = await upsert_shared_jobs(session, [make_source_job("a", body=body)], NOW)
    job = await session.get_one(Job, candidate.job_id, populate_existing=True)
    fake_llm.script("job_extraction", FACTS)
    return job, await extract_job_facts(session, job)


async def test_the_first_split_calls_the_llm_and_stores_the_checked_answer(
    session: AsyncSession, fake_llm: FakeLLM
):
    job, extracted = await _extracted_job(session, fake_llm)
    fake_llm.script("requirement_split", REACT_OR_VUE)

    split = await split_requirements(session, job, extracted)

    assert split.llm_called
    assert split.groups["r0"].atoms == ["React", "Vue"]
    [call] = fake_llm.calls_for("requirement_split")
    assert "React or Vue" in call.messages[-1][1] and "English" not in call.messages[-1][1]
    stored = await session.scalar(select(JobExtraction.split))
    assert stored == REACT_OR_VUE.model_dump(mode="json")


async def test_a_split_job_costs_zero_llm_calls(session: AsyncSession, fake_llm: FakeLLM):
    job, extracted = await _extracted_job(session, fake_llm)
    fake_llm.script("requirement_split", REACT_OR_VUE)
    await split_requirements(session, job, extracted)

    again = await split_requirements(session, job, extracted)  # unscripted: a call would fail

    assert not again.llm_called
    assert again.groups == {"r0": REACT_OR_VUE.groups[0]}
    assert again.usage.input_tokens == 0


async def test_a_job_with_nothing_to_split_never_calls_the_llm(
    session: AsyncSession, fake_llm: FakeLLM
):
    job, extracted = await _extracted_job(session, fake_llm)
    only_language = Extracted(
        make_facts(requirements=[FACTS.requirements[1]]),
        from_cache=True,
        usage=extracted.usage,
        version_hash=extracted.version_hash,
    )

    split = await split_requirements(session, job, only_language)

    assert split.groups == {} and not split.llm_called


async def test_a_split_made_with_another_prompt_or_model_is_made_again(
    session: AsyncSession, fake_llm: FakeLLM
):
    job, extracted = await _extracted_job(session, fake_llm)
    fake_llm.script("requirement_split", REACT_OR_VUE, REACT_OR_VUE)
    await split_requirements(session, job, extracted)
    await session.execute(update(JobExtraction).values(split_version_hash="an older prompt"))

    again = await split_requirements(session, job, extracted)

    assert again.llm_called


async def test_a_new_extraction_of_a_changed_posting_is_split_again(
    session: AsyncSession, fake_llm: FakeLLM
):
    job, extracted = await _extracted_job(session, fake_llm)
    fake_llm.script("requirement_split", REACT_OR_VUE, REACT_OR_VUE)
    await split_requirements(session, job, extracted)

    changed, re_extracted = await _extracted_job(
        session, fake_llm, body="[description]\nReact or Vue, now remote."
    )
    again = await split_requirements(session, changed, re_extracted)

    assert again.llm_called  # the new facts may ask for other things
