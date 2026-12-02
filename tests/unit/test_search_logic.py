from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.app.jobs.candidate import Candidate
from src.app.search.plan import build_plan, source_query
from src.app.search.prefilter import office_abroad, prefilter_reason, residence_abroad
from src.app.search.relevance import rank
from src.core.relevance import title_relevance
from src.models.profile import Constraints, Preferences

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
ROLES = ("Frontend Engineer", "Full-Stack Developer")


def candidate(title: str, days_old: int | None = 1) -> Candidate:
    return Candidate(
        job_id=uuid4(),
        title=title,
        posted_at=None if days_old is None else NOW - timedelta(days=days_old),
    )


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Frontend Engineer", 2),
        ("Frontend Developer", 2),  # developer = engineer
        ("Desarrollador Frontend", 2),  # and so is the Spanish word
        ("Senior Frontend Engineer", 2),  # seniority says nothing about the role
        ("Backend Engineer", 1),  # shares only "engineer"
        ("Product Designer", 0),
    ],
)
def test_title_relevance_counts_shared_role_words(title: str, expected: int):
    assert title_relevance(title, ROLES) == expected


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Front-end Web Angular Senior", "Frontend Engineer"),  # was 0: "front" + "end"
        ("Frontend Developer", "Front-End Developer"),
        ("Fullstack Developer", "Full-Stack Developer"),
        ("Full Stack Developer", "Full-Stack Developer"),
        ("Desarrolladores React", "React Developer"),  # Spanish plural
    ],
)
def test_spellings_with_and_without_a_hyphen_or_a_plural_still_match(title: str, role: str):
    plain = title_relevance(role, (role,))
    assert 0 < title_relevance(title, (role,)) <= plain


def test_without_target_roles_every_title_is_equally_relevant():
    assert title_relevance("Frontend Engineer", ()) == 0


def test_rank_puts_relevant_titles_first_then_newer_ones_then_undated_ones():
    designer = candidate("Product Designer", days_old=0)
    old_frontend = candidate("Frontend Developer", days_old=20)
    new_frontend = candidate("Frontend Engineer", days_old=2)
    undated_frontend = candidate("Frontend Engineer", days_old=None)
    backend = candidate("Backend Engineer", days_old=1)

    ranked = rank([designer, old_frontend, backend, undated_frontend, new_frontend], ROLES)

    assert ranked == [new_frontend, old_frontend, undated_frontend, backend, designer]


def test_rank_without_roles_is_just_newest_first():
    older, newer = candidate("A", days_old=5), candidate("B", days_old=1)

    assert rank([older, newer], ()) == [newer, older]


@pytest.mark.parametrize(
    ("days_old", "expected"),
    [
        (1, None),
        (30, None),  # exactly at the limit is still fresh
        (31, "too_old"),
        (None, None),  # no date: never a reason to discard
    ],
)
def test_prefilter_reasons(days_old: int | None, expected: str | None):
    job = candidate("Frontend Engineer", days_old=days_old)

    assert prefilter_reason(job, NOW, max_age_days=30) == expected


@pytest.mark.parametrize(("seen_days_ago", "expected"), [(2, None), (30, None), (31, "too_old")])
def test_an_undated_job_is_at_least_as_old_as_the_first_time_we_saw_it(
    seen_days_ago: int, expected: str | None
):
    # Not a guess: a job first seen 31 days ago was published at least 31 days ago.
    job = replace(
        candidate("Frontend Engineer", days_old=None),
        first_seen_at=NOW - timedelta(days=seen_days_ago),
    )

    assert prefilter_reason(job, NOW, max_age_days=30) == expected


@pytest.mark.parametrize(
    ("modality", "accepted", "expected"),
    [
        ("hybrid", ("remote",), "modality"),
        ("onsite", ("remote", "hybrid"), "modality"),
        ("hybrid", ("remote", "hybrid"), None),
        ("remote", ("remote",), None),
        ("unknown", ("remote",), None),  # the source does not say: screening decides
        ("hybrid", (), None),  # the profile does not say: never a reason to discard
    ],
)
def test_a_modality_the_source_declares_and_the_user_does_not_accept_is_discarded(
    modality: str, accepted: tuple[str, ...], expected: str | None
):
    job = replace(candidate("Frontend Engineer"), modality=modality, location_text="Argentina")

    assert prefilter_reason(job, NOW, 30, "AR", accepted) == expected


def test_an_office_abroad_is_the_reason_given_before_the_modality():
    job = replace(candidate("Frontend Engineer"), modality="hybrid", location_text="Chile")

    assert prefilter_reason(job, NOW, 30, "AR", ("remote",)) == "office_abroad"


@pytest.mark.parametrize(
    ("company", "excluded", "expected"),
    [
        ("acme", ("Acme",), "excluded_company"),
        ("acme corp", ("ACME",), "excluded_company"),  # the name as a whole word in the employer's
        ("acmetrics", ("Acme",), None),  # a longer name that merely starts the same way
        ("globant", ("Acme",), None),
        ("", ("Acme",), None),  # no employer named: nothing to compare
    ],
)
def test_an_employer_the_user_excluded_is_discarded(
    company: str, excluded: tuple[str, ...], expected: str | None
):
    job = replace(candidate("Frontend Engineer"), company=company)

    assert prefilter_reason(job, NOW, 30, excluded_companies=excluded) == expected


@pytest.mark.parametrize(
    ("title", "body", "expected"),
    [
        ("Frontend Engineer – Crypto exchange", "", "excluded_keyword"),
        ("Frontend Engineer", "We build a casino platform.", "excluded_keyword"),
        ("Frontend Engineer", "Plataforma de CASINO online", "excluded_keyword"),
        ("Frontend Engineer", "Cryptography experience is a plus.", None),  # whole words only
        ("Frontend Engineer", "A fintech for small shops.", None),
    ],
)
def test_a_word_the_user_excluded_in_the_title_or_text_is_discarded(
    title: str, body: str, expected: str | None
):
    job = replace(candidate(title), raw_text=body)

    assert prefilter_reason(job, NOW, 30, excluded_keywords=("crypto", "Casino")) == expected


def test_the_plan_names_its_roles_and_serializes_for_audit():
    plan = build_plan(Preferences(target_roles=["Frontend Engineer"]))

    assert "Frontend Engineer" in plan.summary()
    assert plan.to_json() == {"kind": "deterministic", "target_roles": ["Frontend Engineer"]}


def test_a_plan_without_roles_still_searches():
    plan = build_plan(Preferences(target_roles=None))

    assert plan.target_roles == ()
    assert "any role" in plan.summary()


def test_a_search_asks_for_the_first_five_roles_and_names_the_others():
    # Each role is a paid Google Jobs search (up to 3 pages): five at most, and never silently.
    roles = ["Frontend", "Backend", "Full-Stack", "Mobile", "QA", "AI Engineer", "Data"]

    plan = build_plan(Preferences(target_roles=roles))

    assert plan.target_roles == ("Frontend", "Backend", "Full-Stack", "Mobile", "QA")
    assert plan.left_out == ("AI Engineer", "Data")
    assert "AI Engineer, Data" in plan.warning()
    assert source_query(tuple(roles), Constraints(country="AR")).target_roles == plan.target_roles


def test_five_roles_or_fewer_leave_nothing_out():
    plan = build_plan(Preferences(target_roles=["Frontend", "Backend"]))

    assert (plan.left_out, plan.warning()) == ((), "")


# --- office abroad -------------------------------------------------------------------------
def at_office(modality: str, location: str, body: str = "3 dias en oficina") -> Candidate:
    return Candidate(uuid4(), "Backend Developer", NOW, modality, location, body)


@pytest.mark.parametrize("modality", ["hybrid", "onsite"])
def test_a_job_that_needs_an_office_in_another_country_is_discarded(modality: str):
    assert prefilter_reason(at_office(modality, "Chile"), NOW, 30, "AR") == "office_abroad"


@pytest.mark.parametrize(
    ("job", "why_it_stays"),
    [
        (at_office("hybrid", "Argentina"), "the office is in the user's country"),
        (at_office("hybrid", "Chile, Argentina"), "one of the offices is in the user's country"),
        (at_office("remote", "Chile"), "remote work crosses borders"),
        (at_office("unknown", "Chile"), "the source does not say where the work happens"),
        (at_office("hybrid", "Remote"), "no country is named"),
        (at_office("hybrid", "Narnia"), "a place the table cannot read is never guessed"),
        (at_office("hybrid", ""), "no place at all"),
    ],
)
def test_any_doubt_keeps_the_job_for_screening(job: Candidate, why_it_stays: str):
    assert office_abroad(job, "AR") is False, why_it_stays


def test_without_the_users_country_nothing_is_discarded_for_its_office():
    assert office_abroad(at_office("hybrid", "Chile"), None) is False


# --- remote, but only for other countries ----------------------------------------------------
def remote_for(residence: str, body: str = "Trabajo 100% remoto") -> Candidate:
    return Candidate(uuid4(), "Backend Developer", NOW, "remote", "Remote", body, "", residence)


def test_a_remote_job_only_for_people_in_other_countries_is_discarded():
    assert prefilter_reason(remote_for("Chile"), NOW, 30, "AR") == "residence_abroad"
    assert prefilter_reason(remote_for("Chile, Peru"), NOW, 30, "AR") == "residence_abroad"


@pytest.mark.parametrize(
    ("job", "why_it_stays"),
    [
        (remote_for("Chile, Argentina, Peru"), "the user's country is one of the listed ones"),
        (remote_for("anywhere"), "fully remote: anyone may apply"),
        (remote_for(""), "the source does not say who may apply"),
        (remote_for("Narnia"), "a place the table cannot read is never guessed"),
    ],
)
def test_a_remote_job_stays_when_there_is_any_doubt(job: Candidate, why_it_stays: str):
    assert residence_abroad(job, "AR") is False, why_it_stays


@pytest.mark.parametrize(
    "job",
    [
        at_office("hybrid", "Chile", "Presencialidad en oficinas de LATAM"),
        remote_for("Mexico", "allowing flexibility in work location globally"),  # Niuro
    ],
)
def test_the_employers_policy_wins_over_what_the_prose_says(job: Candidate):
    """User decision: a declared office or residence elsewhere is enough, whatever the text."""
    assert prefilter_reason(job, NOW, 30, "AR") in {"office_abroad", "residence_abroad"}


def test_a_source_query_carries_what_the_person_looks_for_not_a_sources_vocabulary():
    from src.sources.base import SourceQuery

    query = SourceQuery(
        max_jobs=10,
        target_roles=("Frontend Engineer",),
        country="AR",
        accepted_modalities=("remote",),
    )

    assert (query.target_roles, query.country, query.accepted_modalities) == (
        ("Frontend Engineer",),
        "AR",
        ("remote",),
    )
