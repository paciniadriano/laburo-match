"""Why a search left jobs out: each reason with the profile's values and the exact words that
would change it; a search that leaves no job open leads with the main one."""

from dataclasses import replace

from src.app.profile.store import JudgingProfile
from src.app.screening.discard_reasons import discard_lines, empty_search_hint
from src.models.profile import Constraints, Exclusions

PROFILE = JudgingProfile(
    constraints=Constraints(country="AR", accepted_modalities=["remote"]),
    target_roles=("Frontend Engineer",),
    exclusions=Exclusions(),
    seniority="senior",
    evidence=(),
)


def _hint(discarded: dict[str, int], profile: JudgingProfile = PROFILE) -> str:
    return empty_search_hint(discarded, profile, default_max_age_days=60)


def test_too_old_names_the_age_and_the_phrase_that_widens_it():
    hint = _hint({"too_old": 40, "modality": 12})

    assert "40 were published more than 60 days ago" in hint
    assert "'also show postings up to 90 days old'" in hint


def test_the_profile_age_wins_over_the_default():
    profile = replace(PROFILE, exclusions=Exclusions(max_job_age_days=30))

    assert "more than 30 days ago" in _hint({"too_old": 5}, profile)
    assert "up to 60 days old" in _hint({"too_old": 5}, profile)


def test_a_duplicate_never_explains_an_empty_search():
    """Its opening is shown through the posting that was kept."""
    hint = _hint({"duplicate": 50, "residence_abroad": 3})

    assert "3 are remote only for people who live in other countries" in hint
    assert "nothing in their profile changes that" in hint
    assert _hint({"duplicate": 50}) == ""


def test_nothing_discarded_says_nothing():
    assert _hint({}) == ""
    assert discard_lines({}, PROFILE, default_max_age_days=60) == []


def test_every_reason_is_said_with_its_values_most_jobs_first():
    """'Too old' said neither the limit nor that it can change (Azure session, 2026-12-16)."""
    lines = discard_lines(
        {"duplicate": 9, "too_old": 4, "office_abroad": 20, "modality": 0, "not_eligible": 2},
        PROFILE,
        default_max_age_days=60,
    )

    assert len(lines) == 3  # no duplicate, nothing for a reason with no jobs
    assert lines[0].startswith("20 are hybrid or on-site with every office in another country")
    assert lines[1].startswith("4 were published more than 60 days ago")
    assert "'also show postings up to 90 days old'" in lines[1]
    assert lines[2].startswith("2 ask for something their profile does not meet")


def test_modality_offers_the_next_step_towards_an_office():
    remote_only = _hint({"modality": 9})
    hybrid = replace(
        PROFILE, constraints=Constraints(country="AR", accepted_modalities=["remote", "hybrid"])
    )

    assert "(only remote)" in remote_only
    assert "'I also accept hybrid jobs'" in remote_only
    assert "'I also accept on-site jobs'" in _hint({"modality": 9}, hybrid)


def test_a_seniority_floor_offers_the_level_just_below():
    profile = replace(PROFILE, exclusions=Exclusions(min_seniority="senior"))
    hint = _hint({"below_seniority": 7}, profile)

    assert "a level below senior" in hint
    assert "'also show mid-level jobs'" in hint


def test_exclusions_and_the_avoided_stack_name_what_the_user_chose():
    profile = replace(
        PROFILE,
        exclusions=Exclusions(companies=["Acme"], keywords=["crypto"]),
        avoided_stack=("Java", "PHP"),
    )

    assert "'stop excluding Acme'" in _hint({"excluded_company": 4}, profile)
    assert "'stop excluding crypto'" in _hint({"excluded_keyword": 4}, profile)
    stack = _hint({"avoided_stack": 4}, profile)
    assert "(Java, PHP)" in stack
    assert "'show me jobs that require Java too'" in stack


def test_not_eligible_points_to_what_was_left_out():
    assert "list_jobs with status='filtered'" in _hint({"not_eligible": 6})
