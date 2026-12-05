import json
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.evidence import years_of
from src.app.profile.seed import seed_sample_profile
from src.db.models import Evidence, Profile, User
from src.models.profile import Exclusions

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"
SAMPLE: dict[str, Any] = json.loads((SAMPLES / "sample_evidence.json").read_text())
CV_PDF = (SAMPLES / "sample_cv.pdf").read_bytes()


async def _count(session: AsyncSession, table: type) -> int:
    return await session.scalar(select(func.count()).select_from(table)) or 0


async def test_seed_creates_a_complete_profile_with_evidence(session: AsyncSession):
    result = await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=30)

    assert result.evidence_seeded == 31
    assert await _count(session, User) == 1
    assert await _count(session, Profile) == 1
    assert await _count(session, Evidence) == 31
    row = (await session.execute(select(Profile))).scalar_one()
    assert row.is_complete is True
    assert row.constraints["country"] == "AR"
    assert row.exclusions["max_job_age_days"] == 30


async def test_seeded_languages_carry_their_cefr_level(session: AsyncSession):
    await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=30)

    rows = await session.scalars(select(Evidence).where(Evidence.kind == "language"))
    levels = {row.language: (row.cefr, row.level_source) for row in rows}
    assert levels == {
        "es": ("C2", "self_assessed"),
        "en": ("C1", "certificate"),  # from the certificate table: "Cambridge C1 Advanced"
        "pt": ("B1", "self_assessed"),
    }


async def test_running_the_seed_twice_changes_nothing(session: AsyncSession):
    await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=30)
    ids_before = set(await session.scalars(select(Evidence.id)))

    await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=30)

    assert await _count(session, User) == 1
    assert await _count(session, Evidence) == 31
    assert set(await session.scalars(select(Evidence.id))) == ids_before  # same rows, not new ones


async def test_react_rests_on_both_jobs_and_has_no_years_of_its_own(session: AsyncSession):
    await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=30)

    rows = list(await session.scalars(select(Evidence)))
    react = next(row for row in rows if row.name == "React")

    # Used at Nimbus and Pampa: that makes it `detailed`; how long is not the jobs' length.
    assert react.based_on == ["E1", "E2"]
    assert years_of(react, date(2026, 11, 22)) is None
    assert react.strength == "detailed"


async def test_a_second_run_picks_up_changed_settings(session: AsyncSession):
    await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=30)

    await seed_sample_profile(session, SAMPLE, CV_PDF, max_job_age_days=14)

    # Read the column, not the ORM object: the upsert bypasses the session's memory.
    exclusions = await session.scalar(select(Profile.exclusions))
    assert Exclusions.model_validate(exclusions).max_job_age_days == 14
