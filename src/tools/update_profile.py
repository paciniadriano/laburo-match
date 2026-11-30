"""`update_profile`, preview step: the user's words become a change to confirm, never a write.

Read it as the steps of the tool. The model call runs before the profile row is locked, so a
slow answer never blocks the user's other writes; the version is compared after locking, and a
profile that changed meanwhile (a new CV) means the change was read against old data. Parts the
code cannot accept are taken out and shown, the rest previews.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile import preview
from src.app.profile.changes import (
    lock_profile,
    profile_blocks,
    read_profile,
    store_preview,
)
from src.app.profile.diff import apply_field_changes, drop_invalid_fields, field_changes
from src.app.profile.labels import check_labels
from src.app.profile.store import active_evidence, stored_suggestions
from src.app.profile.update_parse import parse_change
from src.config.constants import PROFILE_CHANGE_TTL_MINUTES
from src.core import clock
from src.core.errors import ProfileChangedError
from src.models.profile_update import ProfileDiff
from src.models.update_profile import UpdateProfileResult

PREVIEW_HINT = (
    "Show these changes to the user in plain words, including anything not applied or not "
    "understood, and ask them to confirm. Only after they say yes, call update_profile with "
    "apply=true and this change_id. If they correct something, call update_profile again with "
    "their whole answer, corrected: the new preview replaces this one."
)
NO_CHANGES_HINT = (
    "Nothing in the answer changes the profile. Tell the user what was not understood or not "
    "applied, and ask them to say it another way."
)


async def preview_profile_change_tool(
    session: AsyncSession, user_id: UUID, change: str
) -> UpdateProfileResult:
    # 1. Nothing said, nothing to read: no model call.
    if not change.strip():
        return UpdateProfileResult(status="no_changes", next_step_hint=NO_CHANGES_HINT)

    # 2. What the model needs, read without locks: the slow call comes next.
    profile = await read_profile(session, user_id)
    read_version = profile.profile_version
    current = profile_blocks(profile)
    evidence = await active_evidence(session, user_id)
    suggestions = await stored_suggestions(session, user_id)

    # 3. The user's words as a diff.
    parsed = await parse_change(change, current, evidence, suggestions)
    assert isinstance(parsed.output, ProfileDiff)

    # 4. Keep only what code can accept, and say what was taken out.
    labels = check_labels(parsed.output, evidence)
    diff, invalid = drop_invalid_fields(current, labels.diff)
    fields = field_changes(current, apply_field_changes(current, diff))
    not_applied = labels.not_applied + invalid
    if not preview.has_changes(fields, diff):
        return UpdateProfileResult(
            status="no_changes",
            not_applied=not_applied,
            not_understood=diff.not_understood,
            next_step_hint=NO_CHANGES_HINT,
        )

    # 5. Store the preview, bound to the version the diff was read against.
    profile = await lock_profile(session, user_id)
    if profile.profile_version != read_version:
        raise ProfileChangedError()
    stored = await store_preview(session, profile, diff, clock.now())

    # 6. Shape it for the person who confirms.
    return UpdateProfileResult(
        status="preview",
        change_id=str(stored.id),
        expires_in_minutes=PROFILE_CHANGE_TTL_MINUTES,
        changes=preview.field_lines(fields),
        evidence_changes=preview.evidence_lines(diff, {row.label: row for row in evidence}),
        not_applied=not_applied,
        not_understood=diff.not_understood,
        next_step_hint=PREVIEW_HINT,
    )
