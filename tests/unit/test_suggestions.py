"""Which CV suggestions stay open once the profile has answers."""

from datetime import date

from src.app.profile.suggestions import open_suggestions
from src.models.cv_profile import CvInferredFields
from src.models.profile import Constraints, Preferences

INFERRED = CvInferredFields(
    cv_language="es",
    suggested_target_roles=["Front-End Developer", ".NET Developer"],
    suggested_seniority="senior",
    stated_location="Example City",
    stated_citizenships=["AR"],
    counted_until=date(2026, 11, 1),
    dropped_unverified=0,
    dropped_personal=0,
)


def test_everything_is_open_for_a_profile_nobody_has_answered():
    suggested = open_suggestions(INFERRED, Constraints(), Preferences())

    assert suggested is not None
    assert suggested.target_roles == ["Front-End Developer", ".NET Developer"]
    assert (suggested.seniority, suggested.location, suggested.citizenships) == (
        "senior",
        "Example City",
        ["AR"],
    )


def test_a_field_the_user_settled_is_no_longer_suggested_but_the_rest_is():
    saved_roles = Preferences(target_roles=["Full-stack Developer", "AI Engineer"])

    suggested = open_suggestions(INFERRED, Constraints(), saved_roles)

    assert suggested is not None
    assert suggested.target_roles == []  # "ok" must never replace the roles they chose
    assert suggested.seniority == "senior"


def test_a_confirmed_empty_citizenship_list_is_an_answer_but_never_asked_is_not():
    settled = open_suggestions(INFERRED, Constraints(citizenships=[]), Preferences())
    open_ = open_suggestions(INFERRED, Constraints(citizenships=None), Preferences())

    assert settled is not None and settled.citizenships == []
    assert open_ is not None and open_.citizenships == ["AR"]


def test_nothing_is_left_when_every_field_is_settled():
    constraints = Constraints(country="AR", citizenships=["AR"])
    preferences = Preferences(target_roles=["QA Engineer"], seniority="senior")

    assert open_suggestions(INFERRED, constraints, preferences) is None


def test_the_location_reopens_for_office_areas_when_hybrid_is_accepted():
    remote = Constraints(country="AR", citizenships=["AR"], accepted_modalities=["remote"])
    hybrid = remote.model_copy(update={"accepted_modalities": ["remote", "hybrid"]})
    preferences = Preferences(target_roles=["QA Engineer"], seniority="senior")

    assert open_suggestions(INFERRED, remote, preferences) is None
    still_open = open_suggestions(INFERRED, hybrid, preferences)
    assert still_open is not None and still_open.location == INFERRED.stated_location
