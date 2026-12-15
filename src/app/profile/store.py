"""Read the user's profile, and keep its derived `is_complete` flag true to the data."""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.completeness import missing_required_fields
from src.app.profile.evidence import evidence_set_hash
from src.core.errors import ProfileRequiredError, ServerFullError
from src.db.models import CvFile, Evidence, Profile, User
from src.models.cv_profile import CvInferredFields
from src.models.profile import Constraints, Exclusions, Preferences, Seniority

_LABEL = re.compile(r"E(\d+)")


async def load_constraints(session: AsyncSession, user_id: UUID) -> Constraints:
    """The constraints of a complete profile; screening is meaningless without one."""
    profile = await session.get(Profile, user_id)
    if profile is None or not profile.is_complete:
        raise ProfileRequiredError()
    return Constraints.model_validate(profile.constraints)


@dataclass(frozen=True)
class JudgingProfile:
    """The parts of a complete profile that decide which jobs a search keeps and how they are
    judged: eligibility (constraints), the search (roles, exclusions), the fit (evidence,
    seniority) and the technologies whose jobs the user does not want (avoided stack)."""

    constraints: Constraints
    target_roles: tuple[str, ...]
    exclusions: Exclusions
    seniority: Seniority | None
    evidence: tuple[Evidence, ...]  # active items only
    avoided_stack: tuple[str, ...] = ()

    @property
    def evidence_set_hash(self) -> str:
        return evidence_set_hash(self.evidence)


async def load_judging_profile(session: AsyncSession, user_id: UUID) -> JudgingProfile:
    """What searching, screening and listing judge with; meaningless without a complete
    profile."""
    profile = await session.get(Profile, user_id)
    if profile is None or not profile.is_complete:
        raise ProfileRequiredError()
    preferences = Preferences.model_validate(profile.preferences)
    return JudgingProfile(
        Constraints.model_validate(profile.constraints),
        tuple(preferences.target_roles or ()),
        Exclusions.model_validate(profile.exclusions),
        preferences.seniority,
        tuple(await active_evidence(session, user_id)),
        tuple(preferences.avoided_stack or ()),
    )


async def load_target_roles(session: AsyncSession, user_id: UUID) -> tuple[str, ...]:
    """The roles the user is looking for; () when the profile has none yet."""
    profile = await session.get(Profile, user_id)
    if profile is None:
        return ()
    return tuple(Preferences.model_validate(profile.preferences).target_roles or ())


async def existing_user_id(session: AsyncSession, subject: str) -> UUID | None:
    return await session.scalar(select(User.id).where(User.external_id == subject))


async def find_user_id(session: AsyncSession, subject: str) -> UUID:
    """The database id of the caller. A caller with no account has no profile either."""
    user_id = await session.scalar(select(User.id).where(User.external_id == subject))
    if user_id is None:
        raise ProfileRequiredError()
    return user_id


async def subject_of(session: AsyncSession, user_id: UUID) -> str:
    """The identity the auth provider gave the user (`users.external_id`)."""
    return (await session.execute(select(User.external_id).where(User.id == user_id))).scalar_one()


async def ensure_user(
    session: AsyncSession,
    subject: str,
    max_users: int | None = None,
    email: str | None = None,
) -> UUID:
    """The caller's user id, creating the account on first contact.

    Setting up a profile is how a new user arrives, so it must not require one. An upsert, so
    two first calls at once still make one account. With `max_users` (production, where sign-up
    is open), a new account past that many is refused; two sign-ups at the same instant may
    pass it by one, which is accepted. A known `email` is stored, and replaces an older one
    (the user changed it at login); an unknown one never erases what is stored.
    """
    if max_users is not None:
        existing = await session.scalar(select(User.id).where(User.external_id == subject))
        too_many = (await session.scalar(select(func.count()).select_from(User)) or 0) >= max_users
        if existing is None and too_many:
            raise ServerFullError()
    users = insert(User).values(external_id=subject, email=email)
    upsert = users.on_conflict_do_update(
        index_elements=["external_id"],
        set_={"email": func.coalesce(users.excluded.email, User.email)},
    )
    return (await session.execute(upsert.returning(User.id))).scalar_one()


async def ensure_profile(session: AsyncSession, user_id: UUID) -> None:
    """Create the empty profile row if the user has none yet; never touches an existing one."""
    await session.execute(
        insert(Profile).values(user_id=user_id).on_conflict_do_nothing(index_elements=["user_id"])
    )


async def refresh_completeness(session: AsyncSession, user_id: UUID) -> list[str]:
    """Recompute `is_complete` from the stored profile and CV; return what is still missing.

    Called after every write that can change the answer. The row is read `FOR UPDATE`, so a
    concurrent profile edit finishes first and the flag is computed from what it wrote.
    `profile_version` is not bumped: the flag is derived, not an edit, and bumping it would
    reject a pending preview for no reason.
    """
    # populate_existing: an upsert earlier in this session bypassed the ORM, so an object
    # already in memory may hold old values; re-read the row instead of trusting it.
    profile = await session.scalar(
        select(Profile)
        .where(Profile.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if profile is None:
        raise ProfileRequiredError()
    missing = missing_required_fields(
        Constraints.model_validate(profile.constraints),
        Preferences.model_validate(profile.preferences),
        await has_active_cv(session, user_id),
    )
    profile.is_complete = not missing
    await session.flush()
    return missing


async def has_active_cv(session: AsyncSession, user_id: UUID) -> bool:
    return bool(
        await session.scalar(select(exists().where(CvFile.user_id == user_id, CvFile.active)))
    )


async def active_evidence(session: AsyncSession, user_id: UUID) -> list[Evidence]:
    """What currently counts as the user's background: older readings and CVs are inactive."""
    rows = await session.scalars(
        select(Evidence).where(Evidence.user_id == user_id, Evidence.active)
    )
    return list(rows)


async def active_cv_text(session: AsyncSession, user_id: UUID) -> str:
    """The active CV's text as the model read it; "" without one."""
    text = await session.scalar(
        select(CvFile.extracted_text).where(CvFile.user_id == user_id, CvFile.active)
    )
    return text or ""


async def stored_suggestions(session: AsyncSession, user_id: UUID) -> CvInferredFields | None:
    """What the active CV suggested, as `build_profile` showed it; None without a read CV."""
    reading = await session.scalar(
        select(CvFile.profile_build).where(CvFile.user_id == user_id, CvFile.active)
    )
    return None if reading is None else CvInferredFields.model_validate(reading)


async def bump_profile_version(session: AsyncSession, user_id: UUID) -> None:
    """Mark a change to what a preview was computed from: a new CV, its reading, an edit.

    A pending `update_profile` preview names evidence by label and was read against the old
    version, so after this it can no longer apply (`PROFILE_CHANGED`).
    """
    await session.execute(
        update(Profile)
        .where(Profile.user_id == user_id)
        .values(profile_version=Profile.profile_version + 1)
    )


async def next_label_number(session: AsyncSession, user_id: UUID) -> int:
    """The number after every label the user ever had, inactive ones included, so a label
    never names two items."""
    labels = await session.scalars(select(Evidence.label).where(Evidence.user_id == user_id))
    numbers = [int(match[1]) for label in labels if (match := _LABEL.fullmatch(label))]
    return max(numbers, default=0) + 1
