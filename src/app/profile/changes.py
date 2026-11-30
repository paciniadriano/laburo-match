"""Store `update_profile` previews in `profile_changes`, one pending per user.

A preview is bound to the `profile_version` it was computed from, so applying it later can
refuse a profile that changed in between. Storing one retires the previous pending preview
in the same transaction, after locking the profile row: two previews at once then run one
after the other, the second sees the first and retires it, and the last one wins. The partial
unique index on pending rows stays as the database's own guarantee.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.diff import ProfileBlocks
from src.config.constants import PROFILE_CHANGE_TTL_MINUTES
from src.core.errors import ProfileRequiredError
from src.db.models import Profile, ProfileChange
from src.models.profile import Constraints, Exclusions, Preferences, WritingStyle
from src.models.profile_update import ProfileDiff


async def read_profile(session: AsyncSession, user_id: UUID) -> Profile:
    """The user's profile row, without a lock: for reads before a slow call."""
    profile = await session.get(Profile, user_id, populate_existing=True)
    if profile is None:
        raise ProfileRequiredError()
    return profile


async def lock_profile(session: AsyncSession, user_id: UUID) -> Profile:
    """The user's profile row, locked until the caller commits, with its current version."""
    profile = await session.scalar(
        select(Profile)
        .where(Profile.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if profile is None:
        raise ProfileRequiredError()
    return profile


def profile_blocks(profile: Profile) -> ProfileBlocks:
    return ProfileBlocks(
        constraints=Constraints.model_validate(profile.constraints),
        preferences=Preferences.model_validate(profile.preferences),
        exclusions=Exclusions.model_validate(profile.exclusions),
        writing_style=WritingStyle.model_validate(profile.writing_style),
    )


async def pending_diff(
    session: AsyncSession, user_id: UUID, base_version: int, now: datetime
) -> ProfileDiff | None:
    """The diff of the user's unexpired pending preview, if it was read against `base_version`.

    It is context for the next request, never applied from here: "the rest is fine" only
    means something next to what was shown. A preview made against an older version is left
    out, since its labels may not hold any more.
    """
    change = await session.scalar(
        select(ProfileChange).where(
            ProfileChange.user_id == user_id,
            ProfileChange.status == "pending",
            ProfileChange.expires_at > now,
            ProfileChange.base_profile_version == base_version,
        )
    )
    return None if change is None else ProfileDiff.model_validate(change.diff)


async def store_preview(
    session: AsyncSession, profile: Profile, diff: ProfileDiff, now: datetime
) -> ProfileChange:
    """Retire the user's pending preview and store this one. Call after `lock_profile`."""
    await session.execute(
        update(ProfileChange)
        .where(ProfileChange.user_id == profile.user_id, ProfileChange.status == "pending")
        .values(status="superseded")
    )
    change = ProfileChange(
        user_id=profile.user_id,
        base_profile_version=profile.profile_version,
        diff=diff.model_dump(mode="json"),
        status="pending",
        created_at=now,
        expires_at=now + timedelta(minutes=PROFILE_CHANGE_TTL_MINUTES),
    )
    session.add(change)
    await session.flush()
    return change
