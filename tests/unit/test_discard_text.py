"""A discard says the concrete value behind it, so the user knows what to change."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.app.jobs.candidate import Candidate
from src.app.search.prefilter import discard_detail
from src.core.discard_text import discard_text

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def _job(**fields: object) -> Candidate:
    base: dict[str, object] = {"title": "Frontend Developer", "posted_at": None}
    return Candidate(job_id=uuid4(), **(base | fields))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("reason", "job", "detail"),
    [
        ("too_old", _job(), "60"),  # the limit the user sees, not the job's own age
        ("office_abroad", _job(location_text="Santiago, Chile"), "Santiago, Chile"),
        ("residence_abroad", _job(residence_text="Mexico"), "Mexico"),
        ("modality", _job(modality="hybrid"), "hybrid"),
        ("excluded_company", _job(company="Acme Corp"), "Acme"),
        ("excluded_keyword", _job(raw_text="A casino platform"), "casino"),
        ("below_seniority", _job(title="Junior Frontend Developer"), "junior, from its title"),
        ("duplicate", _job(), ""),
    ],
)
def test_the_prefilter_keeps_the_value_behind_each_reason(reason: str, job: Candidate, detail: str):
    got = discard_detail(reason, job, 60, ("Acme", "Globex"), ("crypto", "casino"))

    assert got == detail


@pytest.mark.parametrize(
    ("reason", "detail", "text"),
    [
        (
            "too_old",
            "60",
            "Published more than 60 days ago; many postings that old are already closed.",
        ),
        ("excluded_keyword", "crypto", "Mentions 'crypto', a word you excluded."),
        ("excluded_company", "Acme", "From Acme, an employer you excluded."),
        (
            "avoided_stack",
            "Java, PHP",
            "Requires Java, PHP, which you said you do not want to work with.",
        ),
        ("modality", "onsite", "On-site, a way of working your profile does not accept."),
        (
            "below_seniority",
            "junior, from its title",
            "Below the lowest level you want: junior, from its title.",
        ),
        (
            "office_abroad",
            "Santiago, Chile",
            "Hybrid or on-site, and every office is abroad: Santiago, Chile.",
        ),
    ],
)
def test_a_discard_says_its_value(reason: str, detail: str, text: str):
    assert discard_text(reason, detail) == text


def test_a_row_judged_before_details_existed_keeps_the_general_words():
    assert discard_text("excluded_keyword", "") == "Mentions a word you excluded in your profile."
    assert discard_text("duplicate", "") == "Another posting of the same opening was kept."
