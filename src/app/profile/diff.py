"""Apply the field part of a `ProfileDiff` to the profile blocks, and list what really changes.

Pure functions, so the rules are testable without a database or a model. Applying is plain
replacement (the diff carries whole new values; null means "not mentioned"), and the result is
validated with the same models as the stored profile, so a change can never store a value the
profile itself would reject (a negative commute, notes over 500 characters).
"""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from src.models.profile import Constraints, Exclusions, OfficeArea, Preferences, WritingStyle
from src.models.profile_update import ProfileDiff

# The diff names office areas as text; they enter the profile only resolved (`areas.py`).
_RESOLVED_APART = frozenset({"office_areas"})


@dataclass(frozen=True)
class ProfileBlocks:
    """The editable JSONB blocks of a profile, typed."""

    constraints: Constraints
    preferences: Preferences
    exclusions: Exclusions
    writing_style: WritingStyle


@dataclass(frozen=True)
class FieldChange:
    field: str  # "constraints.country"
    before: Any
    after: Any


def apply_field_changes(
    current: ProfileBlocks, diff: ProfileDiff, areas: list[OfficeArea] | None = None
) -> ProfileBlocks:
    """The blocks with every mentioned field replaced. Raises `ValidationError` if the result
    is not a valid profile. `areas` are the diff's office areas already resolved; None leaves
    the current ones."""
    constraints = _replace(current.constraints, diff.constraints, _RESOLVED_APART)
    if areas is not None:
        constraints = constraints.model_copy(update={"office_areas": areas})
    return ProfileBlocks(
        constraints=constraints,
        preferences=_replace(current.preferences, diff.preferences),
        exclusions=_replace(current.exclusions, diff.exclusions),
        writing_style=_replace(current.writing_style, diff.writing_style),
    )


def drop_invalid_fields(current: ProfileBlocks, diff: ProfileDiff) -> tuple[ProfileDiff, list[str]]:
    """The diff without the fields the profile would reject, and one line per field dropped.

    Same rule as a wrong evidence label: one bad value ("notes" over 500 characters) must not
    cost the user the rest of their answer, and it never reaches the profile.
    """
    dropped: list[str] = []
    sections: dict[str, BaseModel] = {}
    for section in ("constraints", "preferences", "exclusions", "writing_style"):
        change: BaseModel = getattr(diff, section)
        try:
            _replace(getattr(current, section), change, _RESOLVED_APART)
        except ValidationError as error:
            bad = {str(issue["loc"][0]) for issue in error.errors()}
            dropped += [f"{section}.{name}: not a valid value" for name in sorted(bad)]
            change = change.model_copy(update=dict.fromkeys(bad))
        sections[section] = change
    return diff.model_copy(update=sections), dropped


def _replace[Block: BaseModel](
    block: Block, change: BaseModel, apart: frozenset[str] = frozenset()
) -> Block:
    mentioned = {
        name: value
        for name, value in change.model_dump().items()
        if value is not None and name not in apart
    }
    return type(block).model_validate({**block.model_dump(), **mentioned})


def field_changes(before: ProfileBlocks, after: ProfileBlocks) -> list[FieldChange]:
    """Only the fields whose value differs: a model that repeats a current value changes
    nothing, so the preview never shows "AR -> AR"."""
    changes: list[FieldChange] = []
    for section in ("constraints", "preferences", "exclusions", "writing_style"):
        old = getattr(before, section).model_dump()
        new = getattr(after, section).model_dump()
        changes += [
            FieldChange(f"{section}.{name}", old[name], new[name])
            for name in new
            if new[name] != old[name]
        ]
    return changes


def describe_value(value: Any) -> str:
    """How a value reads in the preview. "not set" (never asked) differs from "none"
    (confirmed empty), the same distinction eligibility makes."""
    if value is None:
        return "not set"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(_describe_item(item) for item in value) if value else "none"
    if isinstance(value, dict) and {"amount", "currency", "period"} <= value.keys():
        return f"{value['amount']} {value['currency']} per {value['period']}"
    return str(value)


def _describe_item(item: Any) -> str:
    if isinstance(item, dict) and {"label", "place", "radius_km"} <= item.keys():
        return OfficeArea.model_validate(item).describe()
    return str(item)
