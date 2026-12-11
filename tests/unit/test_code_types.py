"""Code-only requirement types; cases ported from spike 1.7's `levels.py`."""

from typing import Any

import pytest

from src.app.matching.code_types import code_level, is_general_experience
from src.db.models import Evidence
from tests.factories import make_requirement


def _evidence(label: str, kind: str, **columns: Any) -> Evidence:
    defaults = {"strength": "detailed", "active": True, "periods": [], "based_on": []}
    return Evidence(label=label, kind=kind, name=label, **(defaults | columns))


SPANISH = _evidence("L1", "language", language="es", cefr="C2", level_source="user_confirmed")
ENGLISH = _evidence("L2", "language", language="en", cefr="C1", level_source="certificate")
PORTUGUESE = _evidence("L3", "language", language="pt", cefr="B1", level_source="self_assessed")
ITALIAN = _evidence("L4", "language", language="it", cefr=None, level_source=None)
LANGUAGES = [SPANISH, ENGLISH, PORTUGUESE, ITALIAN]


def _language(code: str, cefr: str = ""):
    requirement = make_requirement(type="language", language=code, cefr=cefr)
    return code_level(requirement, LANGUAGES, experience_years=0)


def test_a_language_at_the_level_asked_or_above_is_met():
    assert _language("en", "B2").level == "met"
    assert _language("es", "C2").level == "met"  # native counts as C2
    assert _language("en").level == "met"  # no level asked: speaking it is enough


def test_a_lower_level_is_partial_and_one_level_short_is_a_small_gap():
    assert _language("en", "C2").model_dump(include={"level", "gap_size", "reason"}) == {
        "level": "partial",
        "gap_size": "small",
        "reason": "cefr_lower",
    }


def test_a_self_assessed_level_is_noted_and_two_levels_short_is_a_large_gap():
    result = _language("pt", "C1")

    assert (result.level, result.gap_size, result.self_assessed) == ("partial", "large", True)
    assert result.evidence == ["L3"]


def test_a_language_the_cv_does_not_list_is_missing():
    assert _language("de", "B1").level == "missing"


def test_a_language_without_a_level_is_partial_until_the_user_says_which():
    # Assuming any level would either hide a real gap or invent one.
    result = _language("it", "B2")

    assert (result.level, result.reason) == ("partial", "language_level_unknown")


def test_a_language_requirement_the_model_left_without_a_code_is_not_scored():
    assert _language("", "B2").level == "not_assessable"


def _study(label: str, level: str, status: str) -> Evidence:
    return _evidence(label, "education", education_level=level, education_status=status)


def _education(studies: list[Evidence], years: float = 0, **requirement: Any):
    defaults = {"type": "education", "education_level": "bachelor"}
    return code_level(make_requirement(**(defaults | requirement)), studies, years)


def test_a_completed_degree_at_the_level_or_above_is_met():
    assert _education([_study("S1", "bachelor", "completed")]).level == "met"
    assert _education([_study("S1", "master", "completed")]).level == "met"


def test_an_unfinished_degree_never_meets_a_degree_requirement():
    for status in ("in_progress", "incomplete"):
        result = _education([_study("S1", "bachelor", status)])
        assert (result.level, result.reason) == ("partial", "education_unfinished"), status


def test_a_degree_whose_outcome_is_unknown_is_partial_with_its_own_reason():
    # build_profile asks for it; until then it must not count as finished.
    result = _education([_study("S1", "bachelor", "unknown")])

    assert (result.level, result.reason) == ("partial", "education_status_unknown")


def test_a_course_never_counts_as_a_degree():
    assert _education([_study("S1", "course", "completed")]).level == "missing"


def test_a_lower_completed_degree_is_partial():
    result = _education([_study("S1", "technical", "completed")])

    assert (result.level, result.reason) == ("partial", "education_lower")


def test_no_studies_is_missing():
    assert _education([]).level == "missing"


@pytest.mark.parametrize(
    ("min_years", "years", "level"),
    [(0, 4.5, "met"), (0, 3.0, "missing"), (6, 5.0, "missing"), (6, 6.2, "met")],
)
def test_equivalent_experience_counts_with_enough_years(min_years: float, years: float, level):
    # With no number in the posting, the length of a bachelor's degree stands in.
    result = _education([], years, equivalent_experience_ok=True, min_years=min_years)

    assert result.level == level


def test_equivalent_experience_counts_only_when_the_posting_accepts_it():
    assert _education([], 10).level == "missing"


def test_a_degree_without_a_level_asks_for_studies_beyond_school():
    assert _education([_study("S1", "technical", "completed")], education_level="").level == "met"
    assert _education([_study("S1", "secondary", "completed")], education_level="").level == (
        "partial"
    )


def test_soft_skills_and_conditions_are_never_scored():
    for kind, reason in (("soft", "soft_skill"), ("condition", "condition")):
        result = code_level(make_requirement(type=kind), LANGUAGES, 0)
        assert (result.level, result.reason) == ("not_assessable", reason)


def test_a_linked_type_is_not_resolved_here():
    with pytest.raises(ValueError):
        code_level(make_requirement(type="skill"), LANGUAGES, 0)


@pytest.mark.parametrize(
    "text",
    [
        "5+ years of experience",
        "0 a 3 años de experiencia",
        "A minimum of 3 years of relevant experience",
        "1 to 3 years of related work experience",
        "More than three years of experience",
        "Up to 2 years of experience",
        "Mínimo 3 anos de experiência profissional",
        "10 years of professional experience",
    ],
)
def test_an_amount_of_experience_with_no_subject_is_general(text: str):
    assert is_general_experience(make_requirement(text=text, type="experience"))


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("5 years of Python experience", "experience"),
        ("3+ years of experience with Vue", "experience"),
        ("4+ years of experience as a full-stack developer", "experience"),
        ("5 years of full-stack development experience", "experience"),
        ("2+ years of hands-on experience with", "experience"),
        ("3 years leading teams", "experience"),
        ("5+ years of experience", "skill"),
    ],
)
def test_experience_with_a_subject_or_another_type_is_left_to_the_linker(text: str, kind: str):
    assert not is_general_experience(make_requirement(text=text, type=kind))
