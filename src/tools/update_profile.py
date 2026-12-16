"""`update_profile`: the user's words become a preview to confirm; a confirmed preview is saved.

Read each function as the steps of one mode of the tool. In the preview, the model call runs
before the profile row is locked, so a slow answer never blocks the user's other writes; the
version is compared after locking, and a profile that changed meanwhile (a new CV) means the
change was read against old data. Parts the code cannot accept are taken out and shown, the
rest previews. Applying writes the stored, already checked diff, and only onto the version it
was read against.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile import preview
from src.app.profile.about import about_years_note, check_about, current_about
from src.app.profile.apply import apply_evidence_edits, claim_pending_change, write_profile
from src.app.profile.areas import AreaCheck, coverage_lines, resolve_office_areas
from src.app.profile.changes import (
    lock_profile,
    pending_diff,
    profile_blocks,
    read_profile,
    store_preview,
)
from src.app.profile.completeness import missing_required_fields
from src.app.profile.cv_review import cv_updates
from src.app.profile.diff import (
    ProfileBlocks,
    apply_field_changes,
    drop_invalid_fields,
    field_changes,
)
from src.app.profile.evidence import intervals_of, union_years
from src.app.profile.labels import check_labels
from src.app.profile.store import (
    active_cv_text,
    active_evidence,
    has_active_cv,
    refresh_completeness,
    stored_suggestions,
)
from src.app.profile.update_parse import parse_change
from src.app.search.plan import roles_left_out_note, searched_roles
from src.app.search.runs import has_search_runs
from src.config.constants import PROFILE_CHANGE_TTL_MINUTES
from src.config.settings import get_settings
from src.core import clock
from src.core.errors import ProfileChangedError
from src.db.models import Evidence
from src.models.profile import OfficeArea
from src.models.profile_update import ProfileDiff
from src.models.update_profile import UpdateProfileResult
from src.prompts import next_steps

PREVIEW_HINT = (
    "Show these changes to the user in plain words: a change with an empty `before` as its new "
    "value alone; what each office area covers; the notes; and anything not applied or not "
    "understood as a numbered list, so they can answer each by its number. Never show evidence "
    "labels (E1...): name the item. Ask them to confirm. Only after "
    "they say yes, call update_profile with apply=true and this change_id. If they correct "
    "something, call update_profile again with their whole answer, corrected: the new preview "
    "replaces this one. If missing_required_fields is not empty, the profile will still lack "
    "them once confirmed: ask for them in the same message."
)
APPLIED_HINT = (
    "Saved. Tell the user in one line. If earlier_results_stale is true: when the change "
    "answers the questions of a search, call search_jobs and screen_batch now to judge the jobs "
    "with it, then list_jobs; otherwise analyze nothing now, and add to that line that their "
    "other jobs are analyzed again with it the next time they ask to see them (a job they "
    "open or ask a letter for is checked again then). If missing_required_fields is "
    "not empty, ask for those fields in one message. If cv_updates is not empty, show them as "
    "they are: the CV should say what the profile now says. If they were setting up their "
    f"profile and missing_required_fields is empty, {next_steps.FIND_JOBS}."
)
# What a user tells job by job is often what their CV took for granted ("Git"): the review
# gathers it, and nothing else says it exists.
TOLD_FOR_CV_HINT = (
    " Once per conversation, add to that line, in half a line, that 'how can I improve my CV?' "
    "gathers what they tell for their CV."
)
NO_CHANGES_HINT = (
    "Nothing in the answer changes the profile. If parts were not understood or not applied, "
    "tell the user and ask them to say it another way. If they only said they do not have what "
    "was asked, there is nothing to save: in a job review, call list_jobs."
)


async def update_profile_tool(
    session: AsyncSession, user_id: UUID, change: str, apply: bool, change_id: str
) -> UpdateProfileResult:
    """Apply a preview only by its id: the user's words alone can never write the profile."""
    if apply:
        return await apply_profile_change_tool(session, user_id, change_id)
    return await preview_profile_change_tool(session, user_id, change)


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
    pending = await pending_diff(session, user_id, read_version, clock.now())

    # 3. The user's words as a diff; a correction is read next to the preview it answers.
    parsed = await parse_change(change, current, evidence, suggestions, pending)
    assert isinstance(parsed.output, ProfileDiff)

    # 4. Keep only what code can accept, and say what was taken out; office areas named as
    #    text become confirmed places or questions.
    labels = check_labels(parsed.output, evidence)
    about = check_about(labels.diff, change, current_about(evidence))
    areas = await _resolve_areas(session, about.diff, current)
    diff, invalid = drop_invalid_fields(current, _with_area_labels(about.diff, areas))
    new_areas = _new_areas(diff, areas)
    updated = apply_field_changes(current, diff, new_areas)
    fields = field_changes(current, updated)
    not_applied = (
        labels.not_applied + about.not_applied + (areas.not_applied if areas else []) + invalid
    )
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
    # What would still be missing once confirmed, so the host can ask for it in this message.
    missing = missing_required_fields(
        updated.constraints, updated.preferences, await has_active_cv(session, user_id)
    )

    # 6. Shape it for the person who confirms.
    return UpdateProfileResult(
        status="preview",
        change_id=str(stored.id),
        expires_in_minutes=PROFILE_CHANGE_TTL_MINUTES,
        changes=preview.field_lines(fields),
        evidence_changes=preview.evidence_lines(diff, {row.label: row for row in evidence}),
        office_areas=await _area_lines(session, areas, new_areas),
        not_applied=not_applied,
        not_understood=diff.not_understood,
        notes=_notes(updated) + _about_notes(diff, evidence),
        is_complete=not missing,
        missing_required_fields=missing,
        next_step_hint=PREVIEW_HINT,
    )


async def apply_profile_change_tool(
    session: AsyncSession, user_id: UUID, change_id: str
) -> UpdateProfileResult:
    # 1. The user's own pending preview, locked: a second "yes" waits, then finds it applied.
    now = clock.now()
    change = await claim_pending_change(session, user_id, change_id, now)
    diff = ProfileDiff.model_validate(change.diff)

    # 2. The fields, only if the profile is still at the version the preview was read against.
    #    Office areas were stored by label: resolving them again gives the places shown.
    profile = await read_profile(session, user_id)
    current = profile_blocks(profile)
    areas = await _resolve_areas(session, diff, current)
    if areas is not None and areas.not_applied:
        raise ProfileChangedError()  # the map changed under the preview: show a fresh one
    blocks = apply_field_changes(current, diff, _new_areas(diff, areas))
    await write_profile(session, user_id, blocks, change.base_profile_version)

    # 3. The evidence edits; the version check above is what keeps their labels valid. What
    #    the CV should now say is read first, by the labels the edits name.
    updates = cv_updates(
        diff, await active_evidence(session, user_id), await active_cv_text(session, user_id)
    )
    await apply_evidence_edits(session, user_id, diff)
    change.status = "applied"

    # 4. What the change means now.
    missing = await refresh_completeness(session, user_id)
    return UpdateProfileResult(
        status="applied",
        is_complete=not missing,
        missing_required_fields=missing,
        earlier_results_stale=await has_search_runs(session, user_id),
        cv_updates=updates,
        next_step_hint=APPLIED_HINT + (TOLD_FOR_CV_HINT if _tells_for_cv(diff) else ""),
    )


async def _resolve_areas(
    session: AsyncSession, diff: ProfileDiff, current: ProfileBlocks
) -> AreaCheck | None:
    """The diff's office areas resolved in the country the change leaves; None if unmentioned."""
    requests = diff.constraints.office_areas
    if requests is None:
        return None
    country = diff.constraints.country or current.constraints.country or ""
    return await resolve_office_areas(
        session, requests, country, get_settings().default_max_commute_km
    )


def _with_area_labels(diff: ProfileDiff, areas: AreaCheck | None) -> ProfileDiff:
    """The diff with its office areas as confirmed labels, which is what a preview stores. When
    none of the named areas resolved, the field is left unmentioned, so a list the person meant
    to change is never emptied by a typo; an explicit empty list ("no office work after all")
    stays empty."""
    if areas is None:
        return diff
    requested = diff.constraints.office_areas
    keep = areas.requests if (areas.requests or not requested) else None
    constraints = diff.constraints.model_copy(update={"office_areas": keep})
    return diff.model_copy(update={"constraints": constraints})


def _new_areas(diff: ProfileDiff, areas: AreaCheck | None) -> list[OfficeArea] | None:
    """The office areas the change sets ([] clears them); None leaves the current ones."""
    if areas is None or diff.constraints.office_areas is None:
        return None
    return areas.areas


def _notes(updated: ProfileBlocks) -> list[str]:
    """What the user should know about the profile they are about to save."""
    roles = tuple(updated.preferences.target_roles or ())
    note = roles_left_out_note(roles[len(searched_roles(roles)) :])
    return [note] if note else []


def _about_notes(diff: ProfileDiff, evidence: list[Evidence]) -> list[str]:
    """Said once, in the preview that saves the text: its years are the user's to round."""
    if not diff.about:
        return []
    today = clock.now().date()
    jobs = [i for row in evidence if row.kind == "experience" for i in intervals_of(row, today)]
    total = int(union_years(jobs) * 10) / 10 if jobs else None
    note = about_years_note(diff.about, total)
    return [note] if note else []


async def _area_lines(
    session: AsyncSession, areas: AreaCheck | None, new_areas: list[OfficeArea] | None
) -> list[str]:
    if areas is None or not new_areas:
        return []
    return areas.notes + await coverage_lines(session, new_areas)


def _tells_for_cv(diff: ProfileDiff) -> bool:
    """Whether the change adds a skill or project the user told, which a CV can show."""
    return any(
        item.kind in ("skill", "project") and item.strength != "weak"
        for item in diff.evidence_added
    )
