from src.app.matching.card_text import (
    NO_REQUIREMENTS,
    fit_badges,
    fit_summary,
    level_badges,
    named_gaps,
)
from src.models.matching import Gap


def _gap(text: str, **fields: object) -> Gap:
    defaults: dict[str, object] = {
        "required": "required",
        "level": "missing",
        "reason": "no_evidence",
    }
    return Gap.model_validate({"text": text, **defaults, **fields})


def test_the_summary_counts_met_requirements_and_names_the_first_gap():
    gaps = [_gap("Kubernetes"), _gap("Go", required="nice_to_have")]
    assert fit_summary(7, 9, gaps) == "Meets 7 of 9 requirements; missing: Kubernetes (required)"


def test_a_gap_that_is_not_required_says_only_missing():
    assert fit_summary(2, 3, [_gap("Go", required="unspecified")]) == (
        "Meets 2 of 3 requirements; missing: Go"
    )


def test_short_years_show_what_was_counted_against_what_was_asked():
    gap = _gap("React", level="partial", reason="years_short", years=2.6667, min_years=5)
    assert fit_summary(4, 5, [gap]) == (
        "Meets 4 and partly 1 of 5 requirements; partly: React (2.7 of 5 years)"
    )


def test_years_the_cv_does_not_show_are_never_shown_as_zero():
    gap = _gap("Python", level="partial", reason="years_not_shown", min_years=3)
    assert fit_summary(4, 5, [gap]) == (
        "Meets 4 and partly 1 of 5 requirements; Python: your CV does not show how many years"
    )


def _short(
    text: str, missing: tuple[str, ...] = (), listed: tuple[str, ...] = (), **fields: object
) -> Gap:
    return _gap(
        text,
        level="partial",
        reason="some_parts_short",
        missing=missing,
        listed_only=listed,
        **fields,
    )


def test_the_count_says_the_partial_requirements_the_band_credits_half():
    # "Meets 1 of 5" next to a Medium band read as a contradiction (blind labels, 2026-12-16).
    gaps = [_short("Generative AI in enterprise environments")] * 3 + [_gap("NLP")]
    assert fit_summary(1, 5, gaps).startswith("Meets 1 and partly 3 of 5 requirements; ")


def test_the_line_names_the_parts_that_are_missing_not_the_whole_requirement():
    gaps = [
        _short("Solid experience in development with Python/Django and React.js", ("Django",)),
        _short("JavaScript (ES6+), HTML5/CSS3, and Tailwind CSS", ("Tailwind CSS",)),
    ]
    assert fit_summary(2, 4, gaps) == (
        "Meets 2 and partly 2 of 4 requirements; missing: Django, Tailwind CSS"
    )


def test_names_are_said_once_missing_first_and_at_most_three():
    gaps = [
        _short("Proficiency with Copilot / Claude", ("Copilot", "Claude")),
        _short("AI tooling", ("copilot", "GitHub Actions", "Jira"), listed=("HTML",)),
    ]
    assert named_gaps(gaps) == "missing: Copilot, Claude, GitHub Actions"


def test_parts_the_cv_only_lists_come_after_the_missing_ones():
    gaps = [_short("Django and solid HTML", ("Django",), listed=("HTML", "Django"))]
    assert named_gaps(gaps) == "missing: Django; partly: HTML"


def test_activities_and_nice_to_haves_are_not_named_and_leave_the_first_gap():
    gaps = [
        _gap("Experience managing engineering leads", missing=["engineering lead management"]),
        _gap("AWS services", missing=["AWS service design", "DevOps experience in production"]),
        _gap("Go", required="nice_to_have", missing=["Go"]),
    ]
    assert named_gaps(gaps) == ""
    assert named_gaps([_gap("Rails", missing=["Ruby on Rails", "Microsoft 365"])]) == (
        "missing: Ruby on Rails, Microsoft 365"
    )
    assert fit_summary(1, 3, gaps) == (
        "Meets 1 of 3 requirements; missing: Experience managing engineering leads (required)"
    )


def test_no_gap_is_only_the_pro():
    assert fit_summary(5, 5, []) == "Meets 5 of 5 requirements"


def test_a_matched_job_with_nothing_scored_says_its_posting_lists_no_requirements():
    # Found in the C4 session: an empty line let the host say "not calculated yet".
    assert fit_summary(0, 0, []) == NO_REQUIREMENTS
    assert "open its link" in NO_REQUIREMENTS


def test_a_job_never_matched_has_no_summary():
    assert fit_summary(0, 0, [], matched=False) == ""


def test_badges_show_qualifiers_except_the_gap_already_in_the_summary():
    qualified = dict(level="partial", reason="listed_without_level", qualifier="advanced")
    gaps = [_gap("Node.js", **qualified), _gap("Kubernetes"), _gap("SQL", **qualified)]

    assert fit_badges(gaps) == ['SQL: asks for "advanced", your CV only lists it']


def test_no_qualifier_gives_no_badge():
    assert fit_badges([_gap("Kubernetes"), _gap("Go")]) == []


def test_the_level_a_job_site_lists_is_a_badge_only_when_the_title_names_none():
    # User decision on 2026-12-17: a level in the title is already on the card.
    assert level_badges("Desarrollador Full Stack", "mid") == ["Seniority: Mid-level"]
    assert level_badges("Data Engineer", "staff") == ["Seniority: Staff"]
    assert level_badges("Senior Data Engineer", "mid") == []
    assert level_badges("Data Engineer", None) == []
