"""Which required profile fields are still missing (`specs/system.md` §8).

`is_complete` is never set by hand: every profile write stores `not missing_required_fields(...)`,
and the same list tells the user what is left to answer.

A field counts as answered when the user has said something usable about it. A confirmed empty
list of work authorizations is an answer ("none besides my country"); an empty list of target
roles or modalities is not, because a search with nothing to look for cannot run. Office
areas are required only from someone who accepts hybrid or on-site work: a remote-only search
never asks where they live.
"""

from src.models.profile import Constraints, Preferences

REQUIRED_FIELDS = (
    "country",
    "work_authorizations",
    "accepted_modalities",
    "office_areas",  # only when hybrid or on-site work is accepted
    "target_roles",
    "cv",
)


def missing_required_fields(
    constraints: Constraints, preferences: Preferences, has_active_cv: bool
) -> list[str]:
    """The required fields without a usable answer, in the order setup asks for them."""
    office_work = bool({"hybrid", "onsite"} & set(constraints.accepted_modalities or []))
    answered = {
        "country": bool(constraints.country),
        "work_authorizations": constraints.work_authorizations is not None,
        "accepted_modalities": bool(constraints.accepted_modalities),
        "office_areas": not office_work or bool(constraints.office_areas),
        "target_roles": bool(preferences.target_roles),
        "cv": has_active_cv,
    }
    return [field for field in REQUIRED_FIELDS if not answered[field]]
