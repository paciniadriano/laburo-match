"""Word a checked `ProfileDiff` for the person who confirms it.

The host shows these lines as they are, so each one names the item by what the user knows
(the job title, the language), never by its label. A field that had no value has no "before":
its first value is shown alone, never as "not set -> X".
"""

from collections.abc import Mapping

from src.app.profile.diff import FieldChange, describe_value
from src.db.models import Evidence
from src.models.profile_update import ProfileDiff
from src.models.update_profile import FieldChangeLine

_STATUS_WORDS = {
    "completed": "completed",
    "in_progress": "still studying",
    "incomplete": "left unfinished",
}


def field_lines(changes: list[FieldChange]) -> list[FieldChangeLine]:
    return [
        FieldChangeLine(
            field=change.field,
            before="" if change.before in (None, []) else describe_value(change.before),
            after=describe_value(change.after),
        )
        for change in changes
    ]


def evidence_lines(diff: ProfileDiff, by_label: Mapping[str, Evidence]) -> list[str]:
    """One line per evidence edit. Labels were checked, so every one is in `by_label`."""

    def name(label: str) -> str:
        return by_label[label].name

    lines = [
        f"{name(edit.label)}: level {edit.cefr}, confirmed by you"
        if edit.label
        else f"New language {edit.language}: level {edit.cefr}, confirmed by you"
        for edit in diff.language_levels
    ]
    lines += [f"{name(label)}: you still work there" for label in diff.ongoing_confirmed]
    lines += [f"{name(job.label)}: ended in {job.last_month}" for job in diff.jobs_ended]
    lines += [
        f"{name(edit.label)}: {_STATUS_WORDS[edit.status]}, as you said"
        for edit in diff.education_status
    ]
    for item in diff.evidence_added:
        where = ", used at " + ", ".join(name(label) for label in item.based_on)
        lines.append(
            f'New {item.kind} {item.name}{where if item.based_on else ""}: "{item.statement}"'
        )
    if diff.about is not None:
        lines.append(f'About me: "{diff.about}"' if diff.about else "About me: removed")
    return lines


def has_changes(fields: list[FieldChange], diff: ProfileDiff) -> bool:
    return bool(
        fields
        or diff.language_levels
        or diff.ongoing_confirmed
        or diff.jobs_ended
        or diff.education_status
        or diff.evidence_added
        or diff.about is not None
    )
