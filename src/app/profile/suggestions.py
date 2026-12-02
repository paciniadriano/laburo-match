"""Which CV suggestions are still open: only for what the profile has not settled.

A suggestion is a proposal for a field nobody has answered yet. Once the user has set a value
(or confirmed it empty), the CV's suggestion is old news: showing it as pending would invite an
"ok" that overwrites what they chose. `build_profile` and the `update_profile` parser read it
through this one function, so what the user is shown and what "ok" accepts never differ.
"""

from src.models.build_profile import SuggestedFields
from src.models.cv_profile import CvInferredFields
from src.models.profile import Constraints, Preferences


def open_suggestions(
    inferred: CvInferredFields, constraints: Constraints, preferences: Preferences
) -> SuggestedFields | None:
    """The suggestions for fields still unset; None when nothing is left to suggest.

    `[]` for citizenships is an answer ("no other citizenship"), so it settles the field;
    only None (never asked) leaves it open.
    """
    suggested = SuggestedFields(
        target_roles=[] if preferences.target_roles else inferred.suggested_target_roles,
        seniority=None if preferences.seniority else inferred.suggested_seniority,
        location="" if _location_settled(constraints) else inferred.stated_location,
        citizenships=[] if constraints.citizenships is not None else inferred.stated_citizenships,
    )
    nothing_left = not (
        suggested.target_roles
        or suggested.seniority
        or suggested.location
        or suggested.citizenships
    )
    return None if nothing_left else suggested


def _location_settled(constraints: Constraints) -> bool:
    """The CV's location answers two fields: the country, and, for someone who accepts hybrid or
    on-site work, where they can go to an office. It stays open while either is unanswered."""
    office_work = bool({"hybrid", "onsite"} & set(constraints.accepted_modalities or []))
    return bool(constraints.country) and not (office_work and constraints.office_areas is None)
