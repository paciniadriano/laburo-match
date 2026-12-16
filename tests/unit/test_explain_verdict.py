"""The one-line verdict `explain_match` opens with."""

from src.app.matching.explain import _may_and_fit
from src.db.models import RunJob


def test_a_requirement_ending_in_a_period_does_not_end_the_verdict_twice():
    gap = {
        "text": "Strong fundamentals and experience shipping production systems.",
        "required": "unspecified",
        "level": "partial",
        "reason": "partly_covered",
    }
    row = RunJob(
        eligibility="eligible",
        fit_band="high",
        requirements_met=2,
        requirements_scored=3,
        gaps=[gap],
    )

    assert _may_and_fit(row) == (
        "You may apply; high fit. Meets 2 and partly 1 of 3 requirements; partly: Strong "
        "fundamentals and "
        "experience shipping production systems."
    )
