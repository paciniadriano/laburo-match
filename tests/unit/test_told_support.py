from typing import Any

from src.app.profile.told_support import repoint, successor
from src.core.text import normalize_name
from src.db.models import Evidence


def _row(label: str, kind: str, name: str, **columns: Any) -> Evidence:
    defaults: dict[str, Any] = {"periods": [], "strength": "detailed", "based_on": []}
    return Evidence(
        label=label, kind=kind, name=name, normalized_name=normalize_name(name),
        **(defaults | columns),
    )  # fmt: skip


OLD_JOB = _row("E1", "experience", "Front-End Developer at Acme", periods=[["2016-07-01", None]])
OLD_STUDY = _row("E2", "education", "Computer Science", periods=[])


def test_the_same_job_by_name_takes_the_old_ones_place():
    fresh = [
        _row("E9", "experience", "Front-End Developer at ACME", periods=[["2016-07-01", None]])
    ]
    assert successor(OLD_JOB, fresh) == "E9"


def test_a_job_whose_title_changed_is_found_by_its_start():
    fresh = [
        _row("E9", "experience", "Full-Stack Developer at Acme", periods=[["2016-07-01", None]]),
        _row("E10", "experience", "Developer at Pampa", periods=[["2012-01-01", "2016-06-01"]]),
    ]
    assert successor(OLD_JOB, fresh) == "E9"


def test_two_new_jobs_starting_the_same_month_are_not_guessed():
    fresh = [
        _row("E9", "experience", "Developer at Acme", periods=[["2016-07-01", None]]),
        _row("E10", "experience", "Teacher at a school", periods=[["2016-07-01", None]]),
    ]
    assert successor(OLD_JOB, fresh) is None


def test_another_kind_with_the_same_name_is_not_the_same_thing():
    fresh = [_row("E9", "project", "Computer Science")]
    assert successor(OLD_STUDY, fresh) is None


def test_a_told_skill_moves_to_the_new_label_and_stays_detailed():
    python = _row("E5", "skill", "Python", source="user", based_on=["E1", "E7"])

    changed = repoint(python, {"E1": "E9"}, active_labels={"E7", "E9"})

    assert changed
    assert (python.based_on, python.strength) == (["E9", "E7"], "detailed")


def test_a_told_skill_left_with_no_support_becomes_a_mention():
    python = _row("E5", "skill", "Python", source="user", based_on=["E1"])

    assert repoint(python, {"E1": None}, active_labels={"E9"})
    assert (python.based_on, python.strength) == ([], "mention")


def test_a_basic_skill_stays_weak_and_a_supported_one_is_left_alone():
    basic = _row("E5", "skill", "Go", source="user", strength="weak", based_on=["E1"])
    fine = _row("E6", "skill", "SQL", source="user", based_on=["E9"])

    assert repoint(basic, {"E1": None}, active_labels={"E9"})
    assert basic.strength == "weak"
    assert not repoint(fine, {"E1": None}, active_labels={"E9"})
