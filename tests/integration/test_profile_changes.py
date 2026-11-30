import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.changes import lock_profile, store_preview
from src.app.profile.store import ensure_profile, ensure_user
from src.core.errors import ProfileRequiredError
from src.db.models import ProfileChange
from src.models.profile_update import ProfileDiff
from tests.factories import make_diff

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


async def _new_user(session: AsyncSession, subject: str):
    user_id = await ensure_user(session, subject)
    await ensure_profile(session, user_id)
    return user_id


async def _statuses(session: AsyncSession, user_id) -> list[tuple[str, str | None]]:
    rows = await session.scalars(
        select(ProfileChange)
        .where(ProfileChange.user_id == user_id)
        .order_by(ProfileChange.created_at)
    )
    return [(row.status, row.diff["constraints"]["country"]) for row in rows]


async def test_a_preview_is_bound_to_the_version_and_expires(session: AsyncSession):
    user_id = await _new_user(session, "ana")
    profile = await lock_profile(session, user_id)
    diff = make_diff(constraints={"country": "AR"}, ongoing_confirmed=["E1"])

    change = await store_preview(session, profile, diff, NOW)

    assert change.status == "pending"
    assert change.base_profile_version == profile.profile_version
    assert change.expires_at == NOW + timedelta(minutes=60)
    assert ProfileDiff.model_validate(change.diff) == diff


async def test_a_new_preview_supersedes_the_pending_one(session: AsyncSession):
    user_id = await _new_user(session, "ana")
    profile = await lock_profile(session, user_id)

    await store_preview(session, profile, make_diff(constraints={"country": "AR"}), NOW)
    later = NOW + timedelta(minutes=1)
    await store_preview(session, profile, make_diff(constraints={"country": "UY"}), later)

    assert await _statuses(session, user_id) == [("superseded", "AR"), ("pending", "UY")]


async def test_another_users_pending_preview_is_left_alone(session: AsyncSession):
    ana = await _new_user(session, "ana")
    bea = await _new_user(session, "bea")
    await store_preview(
        session, await lock_profile(session, bea), make_diff(constraints={"country": "CL"}), NOW
    )

    await store_preview(
        session, await lock_profile(session, ana), make_diff(constraints={"country": "AR"}), NOW
    )

    assert await _statuses(session, bea) == [("pending", "CL")]


async def test_a_user_without_a_profile_cannot_preview(session: AsyncSession):
    user_id = await ensure_user(session, "ana")

    with pytest.raises(ProfileRequiredError):
        await lock_profile(session, user_id)


async def test_two_previews_at_once_run_in_turn_and_the_last_one_wins(
    committed_sessions: async_sessionmaker[AsyncSession],
):
    async with committed_sessions() as setup, setup.begin():
        user_id = await _new_user(setup, "ana")

    async def preview(session: AsyncSession, country: str, now: datetime) -> None:
        profile = await lock_profile(session, user_id)
        await store_preview(session, profile, make_diff(constraints={"country": country}), now)

    async with committed_sessions() as first, committed_sessions() as second:
        await preview(first, "AR", NOW)  # holds the profile lock: not committed yet
        waiting = asyncio.create_task(preview(second, "UY", NOW + timedelta(seconds=1)))
        await asyncio.sleep(0.2)
        assert not waiting.done()  # blocked on the lock, instead of inserting a second pending

        await first.commit()
        await waiting
        await second.commit()

    async with committed_sessions() as check:
        assert await _statuses(check, user_id) == [("superseded", "AR"), ("pending", "UY")]
