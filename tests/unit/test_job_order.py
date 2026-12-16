from collections.abc import Sequence
from datetime import UTC, datetime

from src.core.job_order import most_useful_first

ROLES = ("Frontend Developer",)
NEW = datetime(2026, 12, 2, tzinfo=UTC)
OLD = datetime(2026, 11, 20, tzinfo=UTC)


def _sorted(jobs: Sequence[tuple[str, str, str | None, datetime | None, str]]) -> list[str]:
    """Each job is (name, eligibility, band, posted_at, title); returns the names in order."""
    ordered = sorted(jobs, key=lambda j: most_useful_first(j[1], j[2], j[3], j[4], ROLES))
    return [name for name, *_ in ordered]


def test_eligible_comes_before_doubtful_whatever_the_band():
    jobs = [
        ("doubtful-high", "doubtful", "high", NEW, "x"),
        ("eligible-low", "eligible", "low", OLD, "x"),
    ]
    assert _sorted(jobs) == ["eligible-low", "doubtful-high"]


def test_within_a_verdict_the_band_comes_before_the_age():
    jobs = [
        ("medium-new", "eligible", "medium", NEW, "x"),
        ("high-old", "eligible", "high", OLD, "x"),
    ]
    assert _sorted(jobs) == ["high-old", "medium-new"]


def test_a_job_without_band_goes_after_the_low_ones():
    # In practice a job with no band is an aggregator's summary that lists no requirement
    # (16 of 117 Google Jobs postings, none of Get on Board's), while a Low one is a real
    # posting the user can judge.
    jobs = [
        ("none", "eligible", None, NEW, "x"),
        ("low", "eligible", "low", OLD, "x"),
        ("medium", "eligible", "medium", NEW, "x"),
    ]
    assert _sorted(jobs) == ["medium", "low", "none"]


def test_within_a_band_the_newest_comes_first_and_undated_is_oldest():
    jobs = [
        ("undated", "eligible", "high", None, "x"),
        ("old", "eligible", "high", OLD, "x"),
        ("new", "eligible", "high", NEW, "x"),
    ]
    assert _sorted(jobs) == ["new", "old", "undated"]


def test_the_title_only_breaks_a_tie():
    jobs = [
        ("oracle-new", "eligible", "high", NEW, "Desarrollador Oracle"),
        ("frontend-old", "eligible", "high", OLD, "Frontend Engineer"),
        ("frontend-new", "eligible", "high", NEW, "Frontend Engineer"),
    ]
    assert _sorted(jobs) == ["frontend-new", "oracle-new", "frontend-old"]
