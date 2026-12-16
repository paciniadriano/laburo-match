"""What `update_profile` returns to the host: a preview to confirm, or nothing to change.

Values are already worded for a person ("not set", "none"), so the host shows them as they are
instead of guessing what null means. Evidence edits are one line each, naming the item.
"""

from typing import Literal

from pydantic import BaseModel


class FieldChangeLine(BaseModel):
    field: str  # "preferences.target_roles"
    before: str  # "" when the field had no value: show the new value alone
    after: str


class UpdateProfileResult(BaseModel):
    status: Literal["preview", "no_changes", "applied"]
    change_id: str = ""  # pass it back with apply=true to save the preview
    expires_in_minutes: int = 0
    changes: list[FieldChangeLine] = []
    evidence_changes: list[str] = []  # "E3 English: level C1, confirmed by you"
    # What each office area covers, and what was adjusted ("Florida is not in the map…").
    office_areas: list[str] = []
    not_applied: list[str] = []  # parts taken out, with the reason
    not_understood: list[str] = []  # parts that fit no field, in the user's words
    notes: list[str] = []  # what the user should know about the change ("only 5 roles…")
    # In a preview, for the profile as it would be once confirmed; after applying, as saved.
    is_complete: bool = False
    missing_required_fields: list[str] = []
    # After applying:
    earlier_results_stale: bool = False  # verdicts of earlier searches used the old profile
    # What the CV should now say, after a job ended, a study's outcome or a language level.
    cv_updates: list[str] = []
    next_step_hint: str
