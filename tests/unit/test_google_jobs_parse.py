"""Reading what Google Jobs (through SerpApi) says about a posting: its age, its stable id and
how the person is hired."""

import base64
import json
from datetime import UTC, datetime, timedelta

import pytest

from src.core import clock
from src.sources.google_jobs import declared_employment, parse_posted_at, stable_external_id

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "ago"),
    [
        ("hace 27 días", timedelta(days=27)),
        ("hace 1 día", timedelta(days=1)),
        ("hace 3 semanas", timedelta(weeks=3)),
        ("hace 17 horas", timedelta(hours=17)),
        ("5 days ago", timedelta(days=5)),
        ("1 day ago", timedelta(days=1)),
        ("17 hours ago", timedelta(hours=17)),
        ("2 weeks ago", timedelta(weeks=2)),
        ("hace 2 meses", timedelta(days=60)),
        ("1 month ago", timedelta(days=30)),
        ("hace 1 mes", timedelta(days=30)),
    ],
)
def test_a_relative_age_is_counted_back_from_now(text: str, ago: timedelta):
    with clock.freeze(NOW):
        assert parse_posted_at(text) == NOW - ago


@pytest.mark.parametrize("text", ["", "   ", "Just posted", "yesterday-ish", "hace unos días"])
def test_an_age_that_cannot_be_read_is_unknown_never_a_guess(text: str):
    with clock.freeze(NOW):
        assert parse_posted_at(text) is None


def test_a_missing_age_is_unknown():
    assert parse_posted_at(None) is None


def _job_id(payload: dict) -> str:
    """Same encoding SerpApi uses: URL-safe base64 of a JSON object, padding removed."""
    raw = json.dumps(payload).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_the_id_is_the_posting_id_inside_job_id_not_the_whole_search_specific_string():
    a = _job_id({"job_title": "Dev", "htidocid": "ABC==", "gl": "ar", "hl": "es"})
    b = _job_id({"job_title": "Dev", "htidocid": "ABC==", "gl": "us", "hl": "en"})
    assert a != b
    assert stable_external_id(a) == stable_external_id(b) == "ABC=="


@pytest.mark.parametrize("job_id", ["not base64 at all!", _job_id({"no": "id"}), ""])
def test_an_undecodable_job_id_falls_back_to_the_whole_string(job_id: str):
    assert stable_external_id(job_id) == job_id


# --- one posting -> SourceJob -------------------------------------------------------------

from pathlib import Path  # noqa: E402

from src.sources.base import FIXTURES_DIR  # noqa: E402
from src.sources.google_jobs import parse_job  # noqa: E402

RECORDINGS = FIXTURES_DIR / "google_jobs"


def _item(**overrides: object) -> dict:
    item: dict = {
        "title": "Frontend Developer",
        "company_name": "Acme",
        "location": "Argentina",
        "via": "BeBee",
        "description": "Build UIs.",
        "job_id": _job_id({"htidocid": "DOC1=="}),
        "detected_extensions": {"posted_at": "3 days ago"},
        "source_link": "https://bebee.com/ar/jobs/x",
        "apply_options": [
            {"title": "LinkedIn", "link": "https://ar.linkedin.com/jobs/view/x"},
            {"title": "Acme", "link": "https://jobs.acme.com/x"},
        ],
    }
    item.update(overrides)
    return item


def test_a_posting_is_normalized_with_its_stable_id_and_age():
    with clock.freeze(NOW):
        job = parse_job(_item())
    assert job is not None
    assert (job.source, job.external_id) == ("google_jobs", "DOC1==")
    assert (job.title, job.company, job.location_text) == (
        "Frontend Developer",
        "Acme",
        "Argentina",
    )
    assert job.posted_at == NOW - timedelta(days=3)
    assert job.body == "Build UIs."


def test_the_apply_route_is_the_first_option_even_when_it_is_a_portal():
    job = parse_job(_item())
    assert job is not None
    assert job.apply_url == "https://ar.linkedin.com/jobs/view/x"


def test_a_company_page_further_down_is_not_promoted_because_it_may_be_another_opening():
    # Google groups other postings under one card, so a later option, even one that names the
    # company, can belong to a different opening. The first option is the `via` portal's own.
    job = parse_job(_item())
    assert job is not None
    assert job.apply_url != "https://jobs.acme.com/x"


def test_without_apply_options_the_route_is_the_portal_page():
    job = parse_job(_item(apply_options=[]))
    assert job is not None
    assert job.apply_url == "https://bebee.com/ar/jobs/x"


def test_work_from_home_is_remote_without_a_residence_and_anywhere_is_only_a_place():
    job = parse_job(_item(location="Anywhere", detected_extensions={"work_from_home": True}))
    assert job is not None
    assert (job.modality, job.residence_text, job.location_text) == ("remote", "", "Anywhere")


def test_without_work_from_home_the_modality_is_unknown():
    job = parse_job(_item())
    assert job is not None
    assert job.modality == "unknown"


def test_the_pay_google_detected_is_kept_as_google_words_it():
    salaried = parse_job(_item(detected_extensions={"salary": "105K–120K a year"}))
    silent = parse_job(_item())

    assert salaried is not None and salaried.salary_text == "105K–120K a year"
    assert silent is not None and silent.salary_text == ""


def test_highlights_are_appended_to_the_body_as_sections():
    highlights = [{"title": "Qualifications", "items": ["React", "TypeScript"]}]
    job = parse_job(_item(job_highlights=highlights))
    assert job is not None
    assert job.body == "Build UIs.\n\n[Qualifications]\n- React\n- TypeScript"


@pytest.mark.parametrize("missing", ["title", "job_id"])
def test_a_posting_without_what_we_cannot_do_without_is_skipped(missing: str):
    item = _item()
    del item[missing]
    assert parse_job(item) is None


def test_a_posting_with_no_link_at_all_is_skipped():
    assert parse_job(_item(apply_options=[], source_link="", share_link="")) is None


def test_garbage_is_skipped():
    assert parse_job("nope") is None
    assert parse_job(None) is None


def test_every_recorded_posting_parses_and_the_same_one_has_the_same_id_across_searches():
    ids: dict[str, set[str]] = {}
    total = 0
    for path in sorted(Path(RECORDINGS).glob("search-*.json")):
        for item in json.loads(path.read_text()).get("jobs_results", []):
            total += 1
            job = parse_job(item)
            assert job is not None, (path.name, item.get("title"))
            assert job.apply_url and job.url
            ids.setdefault(job.external_id, set()).add(item["job_id"])
    assert total >= 30
    assert any(len(raw) > 1 for raw in ids.values())  # shared postings collapse to one id


# --- replay of the recordings ---------------------------------------------------------------

from src.sources.base import SourceQuery  # noqa: E402
from src.sources.google_jobs import SPEC, GoogleJobsReplay, recorded_searches  # noqa: E402


async def test_replay_serves_every_recorded_posting_once_whatever_the_query():
    result = await GoogleJobsReplay(recorded_searches()).fetch(SourceQuery(max_jobs=500))
    assert result.warnings == []
    assert len(result.jobs) == 59  # unique across the recordings, empty answers add none
    assert len({job.external_id for job in result.jobs}) == 59
    assert {job.language for job in result.jobs} == {""}  # hl is not the posting language
    other = await GoogleJobsReplay(recorded_searches()).fetch(
        SourceQuery(max_jobs=500, target_roles=("Gardener",), country="NZ")
    )
    assert [j.external_id for j in other.jobs] == [j.external_id for j in result.jobs]


async def test_replay_respects_max_jobs():
    result = await GoogleJobsReplay(recorded_searches()).fetch(SourceQuery(max_jobs=5))
    assert len(result.jobs) == 5


def test_the_source_is_registered_by_its_spec_and_needs_a_key():
    assert (SPEC.name, SPEC.label, SPEC.key_setting) == (
        "google_jobs",
        "Google Jobs",
        "serpapi_api_key",
    )


@pytest.mark.parametrize(
    ("schedule", "expected"),
    [
        ("Tiempo completo", "full_time"),
        ("Full-time", "full_time"),
        ("Contratista", "freelance"),
        ("Pasantía", "internship"),
        ("Part-time", "part_time"),
        ("Tempo integral", "unknown"),  # a language the table does not have: never a guess
        (None, "unknown"),
    ],
)
def test_how_the_person_is_hired_is_read_from_google_s_words(schedule: object, expected: str):
    assert declared_employment({"schedule_type": schedule}) == expected
