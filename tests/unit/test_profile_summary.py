"""The review stop: one list of questions, from what the CV says and what is still missing."""

from datetime import date

from src.app.profile import summary
from src.db.models import Evidence
from src.models.cv_profile import CvInferredFields

UNTIL = date(2026, 11, 28)


def _row(label: str, kind: str, name: str, **fields: object) -> Evidence:
    defaults: dict[str, object] = {"periods": [], "years": None, "strength": "mention", "quote": ""}
    return Evidence(label=label, kind=kind, name=name, **(defaults | fields))


def _inferred(**fields: object) -> CvInferredFields:
    base: dict[str, object] = {
        "cv_language": "es",
        "suggested_target_roles": ["QA Engineer"],
        "suggested_seniority": "senior",
        "stated_location": "Example City, Argentina",
        "stated_citizenships": [],
        "counted_until": UNTIL,
        "dropped_unverified": 0,
        "dropped_personal": 0,
    }
    return CvInferredFields.model_validate(base | fields)


def _questions(rows: list[Evidence], missing: list[str], **inferred: object) -> list[str]:
    info = _inferred(**inferred)
    experiences = summary.experience_lines(rows, info.counted_until)
    languages = summary.language_lines(rows)
    vague = summary.vague_mentions(rows)
    return summary.review_questions(experiences, languages, vague, info, missing)


def test_only_open_jobs_are_asked_about():
    rows = [
        _row("E1", "experience", "QA at Example", periods=[["2019-07-01", UNTIL.isoformat()]]),
        _row("E2", "experience", "Tester at Sample", periods=[["2015-01-01", "2019-07-01"]]),
    ]

    questions = _questions(rows, missing=[], cv_language="")  # only the jobs matter here

    assert questions == [
        "Are you still working as QA at Example? Its time is counted until 2026-11-28."
    ]


def test_a_language_without_a_level_and_the_unlisted_cv_language_are_asked():
    rows = [_row("E3", "language", "Inglés", language="en", cefr=None, level_source=None)]

    questions = _questions(rows, missing=[])

    assert "What is your level of Inglés? (A1 to C2, or native)" in questions
    assert any("written in 'es' but does not list it" in q for q in questions)


def test_a_complete_profile_with_confirmed_levels_has_nothing_left_to_ask():
    rows = [
        _row("E4", "language", "Spanish", language="es", cefr="C2", level_source="user_confirmed")
    ]

    assert _questions(rows, missing=[]) == []


def test_missing_fields_are_asked_with_what_the_cv_suggests():
    questions = _questions([], missing=["country", "target_roles", "cv"])

    assert questions[-2:] == [
        "Which country do you live in? The CV says: Example City, Argentina.",
        "Which roles are you looking for? The CV suggests: QA Engineer.",
    ]


def test_skills_used_at_work_come_first_then_by_years():
    rows = [
        _row("E5", "skill", "Jira", strength="mention"),
        _row("E6", "skill", "Playwright", strength="detailed", years=3.0),
        _row("E7", "skill", "Postman", strength="detailed", years=5.5),
        _row("E8", "skill", "Python", strength="weak"),
    ]

    top, total = summary.skill_lines(rows)

    assert [line.name for line in top] == ["Postman", "Playwright", "Jira", "Python"]
    assert total == 4
