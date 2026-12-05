"""Seniority badge: the job's words or years against the user's level or years."""

import pytest

from src.app.matching.seniority import level_for_years, seniority_badge
from tests.factories import make_requirement


@pytest.mark.parametrize(
    ("years", "level"),
    [(0.5, "junior"), (2, "mid"), (4.9, "mid"), (5, "senior"), (8, "staff"), (15, "staff")],
)
def test_years_map_to_levels(years, level):
    assert level_for_years(years) == level


@pytest.mark.parametrize(
    ("user_level", "badge"),
    [("junior", "under"), ("mid", "fit"), ("senior", "fit"), ("staff", "over")],
)
def test_the_job_asks_a_range_and_anywhere_inside_it_fits(user_level, badge):
    assert seniority_badge(["mid", "senior"], [], user_level, 0) == badge


def test_staff_and_lead_are_one_step():
    assert seniority_badge(["lead"], [], "staff", 0) == "fit"
    assert seniority_badge(["staff"], [], "lead", 0) == "fit"


def test_the_job_words_beat_its_years():
    # The posting says junior but asks for 5 years somewhere: the words name the level.
    five_years = [make_requirement(min_years=5)]

    assert seniority_badge(["junior"], five_years, "junior", 0) == "fit"


def test_without_words_the_most_years_asked_name_the_level_ignoring_nice_to_have():
    requirements = [
        make_requirement(min_years=3, required="required"),
        make_requirement(min_years=10, required="nice_to_have"),
    ]

    assert seniority_badge([], requirements, "mid", 0) == "fit"  # 3 years -> mid
    assert seniority_badge([], requirements, "junior", 0) == "under"


def test_the_user_profile_level_beats_their_years():
    assert seniority_badge(["senior"], [], "mid", 12) == "under"


def test_without_a_profile_level_the_user_years_decide():
    assert seniority_badge(["senior"], [], None, 6) == "fit"
    assert seniority_badge(["senior"], [], None, 1) == "under"


def test_no_badge_when_either_side_is_unknown():
    assert seniority_badge([], [make_requirement(min_years=0)], "mid", 5) is None
    assert seniority_badge(["senior"], [], None, 0) is None
