"""`build_from_cv`: one LLM call per CV and version, verified evidence, labels that never repeat."""

import asyncio
import uuid
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile import build
from src.app.profile.build import build_from_cv
from src.app.profile.cv.intake import store_cv
from src.db.models import CvFile, Evidence, User
from src.llm.runner import use_backend
from src.models.cv_profile import (
    CvExperience,
    CvLanguage,
    CvOtherItem,
    CvProfileDraft,
    CvSkill,
)
from tests.conftest import SAMPLE_CV
from tests.fakes.fake_llm import FakeLLM
from tests.pdf_factory import CV_PAGE, make_pdf


def sample_reading() -> CvProfileDraft:
    """What a model could answer for the fictional sample CV, with one personal item."""
    return CvProfileDraft(
        cv_language="en",
        experiences=[
            CvExperience(
                title="Senior Frontend Engineer",
                company="Nimbus Logistics",
                start="2022-03",
                end="present",
                quote="Senior Frontend Engineer · Nimbus Logistics (remote)",
            ),
            CvExperience(
                title="Frontend Developer",
                company="Pampa Fintech",
                start="2019-06",
                end="2022-02",
                quote="Frontend Developer · Pampa Fintech",
            ),
        ],
        skills=[
            CvSkill(
                name="React",
                strength="detailed",
                quote="Built a shared component library in React and TypeScript",
                used_in_experiences=[0, 1],
                used_in_other=[],
            ),
            CvSkill(
                name="Docker",
                strength="weak",
                quote="Docker (basic)",
                used_in_experiences=[],
                used_in_other=[],
            ),
        ],
        other_items=[
            CvOtherItem(
                kind="other",
                name="Identity",
                start="",
                end="",
                level="",
                status="",
                quote="DNI 12.345.678",
            ),
        ],
        languages=[
            CvLanguage(
                language="en",
                name="English",
                stated_level="C1",
                certificate="Cambridge C1 Advanced",
                cefr_estimate="C1",
                quote="English: C1 (Cambridge C1 Advanced, 2018)",
            ),
        ],
        suggested_target_roles=["Senior Frontend Engineer"],
        suggested_seniority="senior",
        stated_location="Rosario, Santa Fe, Argentina",
        stated_citizenships=["AR", "IT"],
    )


def example_studio_reading() -> CvProfileDraft:
    """A reading of `CV_PAGE`: one ongoing job."""
    return CvProfileDraft(
        cv_language="en",
        experiences=[
            CvExperience(
                title="Frontend Engineer",
                company="Example Studio",
                start="2020-01",
                end="present",
                quote="Frontend Engineer at Example Studio",
            )
        ],
        skills=[],
        other_items=[],
        languages=[],
        suggested_target_roles=[],
        suggested_seniority="",
        stated_location="",
        stated_citizenships=[],
    )


async def _user_with_cv(session: AsyncSession, pdf: bytes = SAMPLE_CV.read_bytes()) -> uuid.UUID:
    user = User(external_id=f"user-{uuid.uuid4()}")
    session.add(user)
    await session.flush()
    await store_cv(session, user.id, pdf)
    return user.id


async def _evidence(session: AsyncSession, user_id: uuid.UUID, active: bool) -> list[Evidence]:
    rows = await session.scalars(
        select(Evidence)
        .where(Evidence.user_id == user_id, Evidence.active == active)
        .order_by(Evidence.label)
    )
    return list(rows)


async def test_a_cv_becomes_verified_evidence(session: AsyncSession, fake_llm: FakeLLM):
    user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading())

    built = await build_from_cv(session, user_id)

    assert built is not None and not built.from_cache
    rows = await _evidence(session, user_id, active=True)
    by_name = {row.name: row for row in rows}
    # 2 jobs, 2 skills, 1 language; the DNI item never reaches the table.
    assert sorted(row.label for row in rows) == ["E1", "E2", "E3", "E4", "E5"]
    assert "Identity" not in by_name
    assert built.inferred.dropped_personal == 1
    assert by_name["React"].years is not None and by_name["React"].years > 7
    assert by_name["Docker"].strength == "weak"
    english = by_name["English"]
    assert (english.language, english.cefr, english.level_source) == ("en", "C1", "certificate")
    assert built.inferred.stated_citizenships == ["AR", "IT"]


async def test_the_same_cv_is_never_read_twice(session: AsyncSession, fake_llm: FakeLLM):
    user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading())
    await build_from_cv(session, user_id)

    again = await build_from_cv(session, user_id)  # nothing scripted: a call would fail

    assert again is not None and again.from_cache
    assert (again.evidence_stored, again.usage.input_tokens) == (0, 0)
    assert len(fake_llm.calls_for("profile_build")) == 1


async def test_a_new_prompt_reads_the_cv_again_and_labels_keep_counting(
    session: AsyncSession, fake_llm: FakeLLM, monkeypatch: pytest.MonkeyPatch
):
    user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading(), sample_reading())
    await build_from_cv(session, user_id)

    monkeypatch.setattr(build, "version_hash", lambda task, settings: "a-newer-prompt")
    rebuilt = await build_from_cv(session, user_id)

    assert rebuilt is not None and not rebuilt.from_cache
    old = await _evidence(session, user_id, active=False)
    new = await _evidence(session, user_id, active=True)
    assert len(old) == len(new) == 5
    # E1..E5 now name the old reading; the new one starts at E6, so no label names two items.
    assert {row.label for row in new} == {"E6", "E7", "E8", "E9", "E10"}


async def test_a_new_cv_keeps_counting_labels_after_the_old_one(
    session: AsyncSession, fake_llm: FakeLLM
):
    user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading(), example_studio_reading())
    await build_from_cv(session, user_id)

    await store_cv(session, user_id, make_pdf([CV_PAGE]))
    await build_from_cv(session, user_id)

    (job,) = await _evidence(session, user_id, active=True)
    assert (job.label, job.name) == ("E6", "Frontend Engineer at Example Studio")


async def test_present_in_an_old_pdf_is_counted_until_it_was_saved(
    session: AsyncSession, fake_llm: FakeLLM
):
    old_pdf = make_pdf([CV_PAGE], mod_date="D:20240115120000")
    user_id = await _user_with_cv(session, old_pdf)
    fake_llm.script("profile_build", example_studio_reading())

    built = await build_from_cv(session, user_id)

    assert built is not None and built.inferred.counted_until == date(2024, 1, 15)
    (job,) = await _evidence(session, user_id, active=True)
    assert job.periods == [["2020-01-01", "2024-01-15"]]


async def test_a_user_without_a_cv_has_nothing_to_build(session: AsyncSession):
    user = User(external_id=f"user-{uuid.uuid4()}")
    session.add(user)
    await session.flush()

    assert await build_from_cv(session, user.id) is None


class SlowLLM:
    """Takes a moment to answer, so two calls really overlap."""

    def __init__(self, inner: FakeLLM) -> None:
        self.inner = inner

    async def complete(self, **kwargs):  # type: ignore[no-untyped-def]
        await asyncio.sleep(0.3)
        return await self.inner.complete(**kwargs)


async def test_two_calls_at_once_pay_for_one_reading(
    committed_sessions: async_sessionmaker[AsyncSession], fake_llm: FakeLLM
):
    async with committed_sessions() as session, session.begin():
        user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading())  # only one answer: a second call fails

    async def build_once() -> bool:
        async with committed_sessions() as session, session.begin():
            built = await build_from_cv(session, user_id)
            assert built is not None
            return built.from_cache

    with use_backend(SlowLLM(fake_llm)):  # type: ignore[arg-type]
        first = asyncio.create_task(build_once())
        await asyncio.sleep(0.1)  # the first one holds the CV row and is waiting on the model
        second = asyncio.create_task(build_once())
        results = await asyncio.gather(first, second)

    assert sorted(results) == [False, True]  # one read it, the other found it stored
    assert len(fake_llm.calls_for("profile_build")) == 1
    async with committed_sessions() as session:
        cv = await session.scalar(select(CvFile).where(CvFile.user_id == user_id))
        assert cv is not None and cv.profile_build is not None
