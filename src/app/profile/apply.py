"""Apply a confirmed `update_profile` preview: profile fields and evidence edits, in one go.

What is applied is the stored diff, which code already checked when it was previewed; the
profile version it was read against still matching is what makes those checks still true
(every evidence write bumps the version). Evidence is edited or added, never deleted, and each
edited row gets a new content hash, so cached matching results notice the change. A skill the
user told before and tells again is joined into the earlier one (`merge`).
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.about import ABOUT_NAME
from src.app.profile.diff import ProfileBlocks
from src.app.profile.evidence import rehash
from src.app.profile.merge import absorb, same_told_skill
from src.app.profile.store import active_evidence, next_label_number
from src.core.errors import NoPendingChangeError, ProfileChangedError
from src.core.text import normalize_name
from src.db.models import Evidence, Profile, ProfileChange
from src.models.profile_update import JobEnded, LanguageLevelEdit, ProfileDiff, UserEvidenceItem


async def claim_pending_change(
    session: AsyncSession, user_id: UUID, change_id: str, now: datetime
) -> ProfileChange:
    """The user's pending, unexpired preview with this id, locked until commit.

    Someone else's id, a superseded or applied one and an expired one all look the same:
    "no pending change", so a caller can never learn that another user's preview exists. The
    lock makes a second "yes" wait for the first and then find it applied.
    """
    try:
        parsed = UUID(change_id)
    except ValueError:
        raise NoPendingChangeError() from None
    change = await session.scalar(
        select(ProfileChange)
        .where(
            ProfileChange.id == parsed,
            ProfileChange.user_id == user_id,
            ProfileChange.status == "pending",
            ProfileChange.expires_at > now,
        )
        .with_for_update()
    )
    if change is None:
        raise NoPendingChangeError()
    return change


async def write_profile(
    session: AsyncSession, user_id: UUID, blocks: ProfileBlocks, expected_version: int
) -> None:
    """Store the new blocks only if the profile is still at the version the preview saw."""
    result = await session.execute(
        update(Profile)
        .where(Profile.user_id == user_id, Profile.profile_version == expected_version)
        .values(
            constraints=blocks.constraints.model_dump(mode="json"),
            preferences=blocks.preferences.model_dump(mode="json"),
            exclusions=blocks.exclusions.model_dump(mode="json"),
            writing_style=blocks.writing_style.model_dump(mode="json"),
            profile_version=Profile.profile_version + 1,
        )
        .returning(Profile.user_id)
    )
    if result.scalar_one_or_none() is None:
        raise ProfileChangedError()


async def apply_evidence_edits(session: AsyncSession, user_id: UUID, diff: ProfileDiff) -> None:
    by_label = {row.label: row for row in await active_evidence(session, user_id)}
    new_rows: list[Evidence] = []
    for edit in diff.language_levels:
        if edit.label:
            _set_level(by_label[edit.label], edit)
        else:
            new_rows.append(_new_language(user_id, edit))
    for label in diff.ongoing_confirmed:
        row = by_label[label]
        row.counted_until = None  # counts until today from now on
        rehash(row)
    for ended in diff.jobs_ended:
        _close(by_label[ended.label], ended)
    for edit in diff.education_status:
        row = by_label[edit.label]
        row.education_status = edit.status
        rehash(row)
    for item in diff.evidence_added:
        # A skill told again joins what they told before: one told row per skill.
        told = same_told_skill([*by_label.values(), *new_rows], item.name)
        if item.kind == "skill" and told is not None:
            absorb(told, item.statement, item.based_on, item.strength)
        else:
            new_rows.append(_user_evidence(user_id, item))
    if diff.about is not None:  # one "about me": the new text replaces the old one
        for row in by_label.values():
            if row.kind == "about":
                row.active = False
        if diff.about:
            new_rows.append(_about(user_id, diff.about))

    number = await next_label_number(session, user_id)
    for offset, row in enumerate(new_rows):
        row.label = f"E{number + offset}"
        rehash(row)
    session.add_all(new_rows)
    await session.flush()


def _set_level(row: Evidence, edit: LanguageLevelEdit) -> None:
    row.cefr = edit.cefr
    row.level_source = "user_confirmed"
    rehash(row)


def _close(row: Evidence, ended: JobEnded) -> None:
    """Stored ends are the first day after the period, like every other period."""
    year, month = (int(part) for part in ended.last_month.split("-"))
    end = date(year + month // 12, month % 12 + 1, 1).isoformat()
    row.periods = [[start, end if stop is None else stop] for start, stop in row.periods]
    row.counted_until = None
    rehash(row)


def _new_language(user_id: UUID, edit: LanguageLevelEdit) -> Evidence:
    return Evidence(
        user_id=user_id,
        kind="language",
        name=edit.name,
        normalized_name=normalize_name(edit.name),
        periods=[],
        based_on=[],
        quote="",
        strength="mention",
        source="user",
        active=True,
        language=edit.language,
        cefr=edit.cefr,
        level_source="user_confirmed",
    )


def _user_evidence(user_id: UUID, item: UserEvidenceItem) -> Evidence:
    """The user's own claim: their words are stored as its quote, and it has no dates."""
    return Evidence(
        user_id=user_id,
        kind=item.kind,
        name=item.name,
        normalized_name=normalize_name(item.name),
        periods=[],
        based_on=list(item.based_on),
        quote=item.statement,
        strength=item.strength,
        source="user",
        active=True,
    )


def _about(user_id: UUID, text: str) -> Evidence:
    """The user's text about themselves, as they wrote it: letters cite it, matching ignores it."""
    return Evidence(
        user_id=user_id,
        kind="about",
        name=ABOUT_NAME,
        normalized_name=normalize_name(ABOUT_NAME),
        periods=[],
        based_on=[],
        quote=text,
        strength="detailed",
        source="user",
        active=True,
    )
