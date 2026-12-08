"""What the draft tasks read: evidence by label, a job's years never rounded up, the job's
requirements with how the candidate meets them, and the gaps a letter may argue."""

from datetime import date
from typing import Any

from src.app.drafting.inputs import draft_context
from src.db.models import Evidence, Job
from src.models.matching import RequirementLevel
from src.models.profile import Constraints, WritingStyle
from tests.factories import make_requirement

TODAY = date(2026, 12, 8)


def _item(label: str, kind: str, name: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {"strength": "detailed", "periods": [], "based_on": [], "quote": ""}
    fields |= {"source": "cv", "active": True} | columns
    return Evidence(label=label, kind=kind, name=name, **fields)


JOB_ITEM = _item(
    "E1",
    "experience",
    "Frontend Engineer at Nimbus",
    periods=[["2022-01-01", "2026-12-01"]],  # 4.91 years: shown as 4.9
    quote="Built the checkout in React",
)
REACT = _item("E2", "skill", "React", based_on=["E1"], quote="React")
DOCKER = _item("E3", "skill", "Docker", strength="weak", quote="Docker (basic)")
SPRING = _item("E4", "skill", "Spring Boot", source="user", quote="used it at Nimbus")
OLD = _item("E5", "skill", "jQuery", active=False)

POSTING = Job(title="Frontend Developer", company="Acme", language="es", raw_text="Buscamos…")


def _context(constraints: Constraints | None = None, style: WritingStyle | None = None):
    requirements = [
        make_requirement(text="React", min_years=3),
        make_requirement(text="Kubernetes or ECS", required="nice_to_have"),
    ]
    atoms = [["React"], ["Kubernetes", "ECS"]]
    levels = [
        RequirementLevel(level="met", reason="", years=4.96, evidence=["E1", "E2"]),
        RequirementLevel(level="missing", reason="", missing=["Kubernetes", "ECS"], related=["E3"]),
    ]
    return draft_context(
        POSTING,
        requirements,
        atoms,
        levels,
        [JOB_ITEM, REACT, DOCKER, SPRING, OLD],
        constraints or Constraints(country="AR", citizenships=["AR"], work_authorizations=[]),
        style or WritingStyle(),
        "CV text",
        "en",
        TODAY,
    )


def test_the_sections_come_in_the_order_the_prompts_describe():
    text = _context().text

    headers = [line for line in text.splitlines() if line.startswith("## ")]
    assert headers == ["## EVIDENCE", "## PROFILE", "## JOB", "## CV", "## POSTING"]


def test_a_jobs_years_are_never_rounded_up():
    context = _context()

    assert context.job_years == {"E1": 4.9}
    assert "E1 | experience | Frontend Engineer at Nimbus | 4.9 years | Built the checkout" in (
        context.text
    )
    assert "years asked 3, counted 4.9" in context.text  # 4.96 counted, shown as 4.9


def test_evidence_lines_say_where_a_skill_was_used_how_basic_it_is_and_who_said_it():
    context = _context()

    assert "E2 | skill | React | used at E1 | React" in context.text
    assert "E3 | skill | Docker | basic | Docker (basic)" in context.text
    assert "E4 | skill | Spring Boot | told by the user | used it at Nimbus" in context.text
    assert "jQuery" not in context.text and set(context.evidence) == {"E1", "E2", "E3", "E4"}


def test_requirements_cite_labels_and_only_unmet_ones_are_gaps():
    context = _context()

    assert "- [required] React: met; evidence E1, E2; years asked 3, counted 4.9" in context.text
    assert "missing parts: Kubernetes, ECS; related (hints): E3" in context.text
    assert context.gaps == ("Kubernetes or ECS", "Kubernetes", "ECS")
    assert context.atoms == ("React", "Kubernetes", "ECS")


def test_the_profile_tells_an_unanswered_field_from_a_confirmed_empty_one():
    text = _context(
        Constraints(country="AR", citizenships=None, work_authorizations=[]),
        WritingStyle(length="short", signature="Ana"),
    ).text

    assert "Citizenships: not stated" in text
    assert "Work authorizations besides citizenships: none" in text
    assert "length short" in text and "Signature: Ana" in text
