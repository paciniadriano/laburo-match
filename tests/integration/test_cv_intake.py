"""CV intake: the checks before parsing, one active CV per user, and completeness kept true."""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.cv.intake import store_cv
from src.app.profile.store import refresh_completeness
from src.config.constants import CV_MAX_BYTES
from src.core.errors import CvNotPdfError, CvScannedError, CvTooLargeError
from src.db.models import CvFile, Evidence, Profile, User
from tests.conftest import SAMPLE_CV
from tests.pdf_factory import CV_PAGE, make_pdf

SAMPLES = SAMPLE_CV.parent
OTHER_CV = make_pdf([CV_PAGE, CV_PAGE.replace("2020 to 2024", "2018 to 2020")])


async def _new_user(session: AsyncSession) -> uuid.UUID:
    user = User(external_id=f"user-{uuid.uuid4()}")
    session.add(user)
    await session.flush()
    return user.id


async def _active_cvs(session: AsyncSession, user_id: uuid.UUID) -> list[CvFile]:
    rows = await session.scalars(select(CvFile).where(CvFile.user_id == user_id, CvFile.active))
    return list(rows)


async def test_first_upload_creates_the_profile_and_stores_the_text(session: AsyncSession):
    user_id = await _new_user(session)

    stored = await store_cv(session, user_id, SAMPLE_CV.read_bytes())

    (cv,) = await _active_cvs(session, user_id)
    assert (cv.id, cv.page_count, stored.unchanged) == (stored.cv_file_id, 2, False)
    assert "React" in cv.extracted_text
    profile = await session.get(Profile, user_id)
    assert profile is not None and profile.is_complete is False  # a CV alone is not enough


async def test_the_same_pdf_twice_changes_nothing(session: AsyncSession):
    user_id = await _new_user(session)
    first = await store_cv(session, user_id, SAMPLE_CV.read_bytes())

    again = await store_cv(session, user_id, SAMPLE_CV.read_bytes())

    assert (again.cv_file_id, again.unchanged) == (first.cv_file_id, True)
    count = select(func.count()).select_from(CvFile).where(CvFile.user_id == user_id)
    assert await session.scalar(count) == 1


async def test_a_new_cv_replaces_the_old_one_and_its_evidence(session: AsyncSession):
    user_id = await _new_user(session)
    old = await store_cv(session, user_id, SAMPLE_CV.read_bytes())
    session.add(
        Evidence(
            user_id=user_id,
            label="E1",
            kind="skill",
            name="React",
            normalized_name="react",
            strength="detailed",
            content_hash="h",
            cv_file_id=old.cv_file_id,
        )
    )
    await session.flush()

    new = await store_cv(session, user_id, OTHER_CV)

    assert new.replaced_previous is True
    assert [cv.id for cv in await _active_cvs(session, user_id)] == [new.cv_file_id]
    still_active = select(Evidence).where(Evidence.user_id == user_id, Evidence.active)
    assert list(await session.scalars(still_active)) == []


async def test_the_seeded_profile_is_complete_because_of_its_data(
    user_id: uuid.UUID, session: AsyncSession
):
    profile = await session.get(Profile, user_id)
    assert profile is not None and profile.is_complete is True

    await session.execute(update(CvFile).where(CvFile.user_id == user_id).values(active=False))
    assert await refresh_completeness(session, user_id) == ["cv"]


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (b"PK\x03\x04 a zip renamed to .pdf", CvNotPdfError),
        (b"<html>not a pdf</html>", CvNotPdfError),
        (b"%PDF-1.7" + b"0" * CV_MAX_BYTES, CvTooLargeError),
    ],
    ids=["zip", "html", "oversize"],
)
async def test_cheap_checks_reject_before_any_parsing(
    session: AsyncSession, content: bytes, error: type[Exception], monkeypatch
):
    async def must_not_parse(*_: object) -> list[str]:
        raise AssertionError("parsed a file the cheap checks should have rejected")

    monkeypatch.setattr("src.app.profile.cv.intake.read_pdf", must_not_parse)
    with pytest.raises(error):
        await store_cv(session, await _new_user(session), content)


async def test_a_rejected_cv_leaves_the_active_one_in_place(session: AsyncSession):
    user_id = await _new_user(session)
    good = await store_cv(session, user_id, SAMPLE_CV.read_bytes())

    with pytest.raises(CvScannedError):
        await store_cv(session, user_id, (SAMPLES / "hard/scanned.pdf").read_bytes())

    assert [cv.id for cv in await _active_cvs(session, user_id)] == [good.cv_file_id]


async def test_two_uploads_at_once_leave_one_active_cv(
    committed_sessions: async_sessionmaker[AsyncSession],
):
    async with committed_sessions() as session:
        user_id = await _new_user(session)
        await session.commit()

    async def upload(content: bytes) -> None:
        async with committed_sessions() as session:  # one session per concurrent task
            await store_cv(session, user_id, content)
            await session.commit()

    await asyncio.gather(upload(SAMPLE_CV.read_bytes()), upload(OTHER_CV))

    async with committed_sessions() as session:
        assert len(await _active_cvs(session, user_id)) == 1
        total = select(func.count()).select_from(CvFile).where(CvFile.user_id == user_id)
        assert await session.scalar(total) == 2  # both stored, the later one active


async def _version(session: AsyncSession, user_id: uuid.UUID) -> int:
    profile = await session.get(Profile, user_id, populate_existing=True)
    assert profile is not None
    return profile.profile_version


async def test_a_new_cv_bumps_the_profile_version_and_the_same_pdf_does_not(
    session: AsyncSession,
):
    user_id = await _new_user(session)
    await store_cv(session, user_id, SAMPLE_CV.read_bytes())
    after_first = await _version(session, user_id)

    await store_cv(session, user_id, SAMPLE_CV.read_bytes())
    assert await _version(session, user_id) == after_first  # nothing changed

    await store_cv(session, user_id, OTHER_CV)
    assert await _version(session, user_id) == after_first + 1  # a pending preview is now stale
