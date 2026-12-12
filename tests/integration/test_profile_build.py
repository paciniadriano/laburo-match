"""`build_from_cv`: one LLM call per CV and version, verified evidence, labels that never repeat."""

import asyncio
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.build import build_from_cv
from src.app.profile.cv.intake import store_cv
from src.app.profile.evidence import years_of
from src.core import clock
from src.db.models import CvFile, Evidence, Profile, User
from src.llm.runner import use_backend
from tests.conftest import SAMPLE_CV
from tests.factories import example_studio_reading, sample_reading
from tests.fakes.fake_llm import FakeLLM
from tests.pdf_factory import CV_PAGE, make_pdf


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
    # React rests on both jobs, which says where it was used, not for how long.
    assert by_name["React"].based_on == ["E1", "E2"]
    assert years_of(by_name["React"], clock.now().date()) is None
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


async def test_a_reading_made_with_an_older_prompt_is_kept(
    session: AsyncSession, fake_llm: FakeLLM
):
    # Once the user reviewed a reading it is their profile: a prompt or model change must not
    # re-read the CV and wipe what they confirmed.
    user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading())  # one answer: a second reading fails
    await build_from_cv(session, user_id)
    cv = await session.scalar(select(CvFile).where(CvFile.user_id == user_id, CvFile.active))
    assert cv is not None
    cv.profile_build_version = "an-older-prompt"
    await session.flush()

    again = await build_from_cv(session, user_id)

    assert again is not None and again.from_cache
    labels = {row.label for row in await _evidence(session, user_id, active=True)}
    assert labels == {"E1", "E2", "E3", "E4", "E5"}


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
    # Still open, counted until the PDF's date until the user confirms it.
    assert (job.periods, job.counted_until) == ([["2020-01-01", None]], date(2024, 1, 15))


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


async def test_storing_a_reading_bumps_the_profile_version_and_a_cached_one_does_not(
    session: AsyncSession, fake_llm: FakeLLM
):
    user_id = await _user_with_cv(session)

    async def version() -> int:
        profile = await session.get(Profile, user_id, populate_existing=True)
        assert profile is not None
        return profile.profile_version

    before = await version()
    fake_llm.script("profile_build", sample_reading())
    await build_from_cv(session, user_id)
    assert await version() == before + 1  # new labels: a preview naming the old ones is stale

    await build_from_cv(session, user_id)
    assert await version() == before + 1


async def _told_python(session: AsyncSession, user_id: uuid.UUID, based_on: list[str]) -> Evidence:
    told = Evidence(
        user_id=user_id, label="E90", kind="skill", name="Python", normalized_name="python",
        periods=[], based_on=based_on, quote="I used Python at Nimbus", strength="detailed",
        source="user", active=True, content_hash="before",
    )  # fmt: skip
    session.add(told)
    await session.flush()
    return told


async def test_a_new_cv_moves_what_the_user_told_to_the_same_job(
    session: AsyncSession, fake_llm: FakeLLM
):
    user_id = await _user_with_cv(session)
    renamed = sample_reading()
    nimbus = renamed.experiences[0].model_copy(update={"title": "Staff Engineer"})
    renamed = renamed.model_copy(update={"experiences": [nimbus, *renamed.experiences[1:]]})
    fake_llm.script("profile_build", sample_reading(), renamed)
    await build_from_cv(session, user_id)  # E1 = Nimbus Logistics, since 2022-03
    told = await _told_python(session, user_id, ["E1"])

    # Another file with the same text: the quotes of the reading are still in it.
    await store_cv(session, user_id, SAMPLE_CV.read_bytes() + b"\n% re-saved\n")
    await build_from_cv(session, user_id)

    # The new reading stored Nimbus as E91 (labels count on after E90), titled otherwise but
    # started the same month.
    await session.refresh(told)
    assert (told.based_on, told.strength) == (["E91"], "detailed")
    assert told.content_hash != "before"  # cached links notice the change


async def test_a_told_skill_whose_job_left_the_cv_becomes_a_mention(
    session: AsyncSession, fake_llm: FakeLLM
):
    user_id = await _user_with_cv(session)
    fake_llm.script("profile_build", sample_reading(), example_studio_reading())
    await build_from_cv(session, user_id)
    told = await _told_python(session, user_id, ["E1"])

    await store_cv(session, user_id, make_pdf([CV_PAGE]))
    await build_from_cv(session, user_id)

    await session.refresh(told)
    assert (told.based_on, told.strength) == ([], "mention")
