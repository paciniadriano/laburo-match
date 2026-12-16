from src.app.matching.card_text import NO_REQUIREMENTS, fit_badges, fit_summary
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
    assert fit_summary(4, 5, [gap]) == "Meets 4 of 5 requirements; React: 2.7 of 5 years"


def test_years_the_cv_does_not_show_are_never_shown_as_zero():
    gap = _gap("Python", level="partial", reason="years_not_shown", min_years=3)
    assert fit_summary(4, 5, [gap]) == (
        "Meets 4 of 5 requirements; Python: your CV does not show how many years"
    )


def test_no_gap_is_only_the_pro():
    assert fit_summary(5, 5, []) == "Meets 5 of 5 requirements"


def test_a_matched_job_with_nothing_scored_says_its_posting_lists_no_requirements():
    # Found in the C4 session: an empty line let the host say "not calculated yet".
    assert fit_summary(0, 0, []) == NO_REQUIREMENTS
    assert "open its link" in NO_REQUIREMENTS


def test_a_job_never_matched_has_no_summary():
    assert fit_summary(0, 0, [], matched=False) == ""


def test_badges_show_seniority_and_qualifiers_except_the_gap_already_in_the_summary():
    qualified = dict(level="partial", reason="listed_without_level", qualifier="advanced")
    gaps = [_gap("Node.js", **qualified), _gap("Kubernetes"), _gap("SQL", **qualified)]

    assert fit_badges("under", gaps) == [
        "Asks for a higher seniority than yours",
        'SQL: asks for "advanced", your CV only lists it',
    ]


def test_no_seniority_and_no_qualifier_gives_no_badge():
    assert fit_badges(None, [_gap("Kubernetes"), _gap("Go")]) == []
