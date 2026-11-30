import pytest
from pydantic import ValidationError

from src.app.profile.completeness import missing_required_fields
from src.models.profile import Constraints, Preferences, WritingStyle


def _complete() -> tuple[Constraints, Preferences]:
    return (
        Constraints(country="AR", work_authorizations=["AR"], accepted_modalities=["remote"]),
        Preferences(target_roles=["Frontend Engineer"]),
    )


def test_a_complete_profile_misses_nothing():
    constraints, preferences = _complete()
    assert missing_required_fields(constraints, preferences, has_active_cv=True) == []


def test_an_empty_profile_misses_every_required_field_in_setup_order():
    assert missing_required_fields(Constraints(), Preferences(), has_active_cv=False) == [
        "country",
        "work_authorizations",
        "accepted_modalities",
        "target_roles",
        "cv",
    ]


def test_without_a_cv_the_profile_is_not_complete():
    constraints, preferences = _complete()
    assert missing_required_fields(constraints, preferences, has_active_cv=False) == ["cv"]


def test_confirmed_empty_work_authorizations_count_as_answered():
    constraints, preferences = _complete()
    constraints.work_authorizations = []
    assert missing_required_fields(constraints, preferences, has_active_cv=True) == []


@pytest.mark.parametrize("field", ["accepted_modalities", "target_roles"])
def test_an_empty_list_of_what_to_search_is_not_an_answer(field: str):
    constraints, preferences = _complete()
    setattr(constraints if field == "accepted_modalities" else preferences, field, [])
    assert missing_required_fields(constraints, preferences, has_active_cv=True) == [field]


def test_unknown_is_different_from_confirmed_empty():
    # None = never asked; [] = the user said "none". Both survive a JSONB round trip.
    asked = Constraints.model_validate(Constraints(citizenships=[]).model_dump(mode="json"))
    never_asked = Constraints.model_validate(Constraints().model_dump(mode="json"))
    assert asked.citizenships == []
    assert never_asked.citizenships is None


def test_profile_blocks_reject_values_outside_the_contract():
    with pytest.raises(ValidationError):
        Constraints.model_validate({"accepted_modalities": ["anywhere"]})
    with pytest.raises(ValidationError):
        WritingStyle(notes="x" * 501)
