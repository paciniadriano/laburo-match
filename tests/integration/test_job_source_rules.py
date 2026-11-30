"""What the database and the upsert guarantee about `jobs.source`, whichever sources exist."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.store import upsert_shared_jobs
from src.app.profile.store import ensure_user
from src.db.models import Job
from tests.factories import make_source_job

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def _job(source: str, owner: object = None) -> Job:
    return Job(
        id=uuid4(), source=source, external_id=str(uuid4()), owner_user_id=owner, title="T",
        raw_text="x", content_hash="h", first_seen_at=NOW, last_seen_at=NOW,
    )  # fmt: skip


async def test_a_shared_job_from_any_well_formed_source_is_accepted(session: AsyncSession):
    session.add(_job("some_new_portal"))
    await session.flush()


async def test_a_pasted_job_belongs_to_its_owner(session: AsyncSession):
    owner = await ensure_user(session, "someone")
    session.add(_job("pasted", owner))
    await session.flush()


@pytest.mark.parametrize("source", ["pasted", "Bad Name", "", "1portal"])
async def test_a_shared_job_cannot_claim_the_pasted_name_or_a_malformed_one(
    session: AsyncSession, source: str
):
    session.add(_job(source))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_a_private_job_is_always_pasted(session: AsyncSession):
    owner = await ensure_user(session, "someone")
    session.add(_job("getonbrd", owner))
    with pytest.raises(IntegrityError):
        await session.flush()


@pytest.mark.parametrize("source", ["never_registered", "pasted"])
async def test_the_upsert_refuses_a_source_the_registry_does_not_know(
    session: AsyncSession, source: str
):
    with pytest.raises(ValueError, match=source):
        await upsert_shared_jobs(session, [make_source_job("a", source=source)], NOW)
