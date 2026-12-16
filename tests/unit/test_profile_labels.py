from typing import Any

from src.app.profile.labels import check_labels
from src.db.models import Evidence
from src.models.profile_update import JobEnded, LanguageLevelEdit, UserEvidenceItem
from tests.factories import make_diff


def _item(label: str, kind: str, **columns: Any) -> Evidence:
    defaults: dict[str, Any] = {"name": label, "periods": [], "strength": "detailed"}
    return Evidence(label=label, kind=kind, **(defaults | columns))


ACTIVE = [
    _item("E1", "experience", periods=[["2022-03-01", None]]),
    _item("E2", "experience", name="QA at Example", periods=[["2019-07-01", "2022-03-01"]]),
    _item("E3", "language", name="English", language="en"),
    _item("E4", "skill", name="Jest", strength="weak"),
    _item("E5", "education"),
]


def _evidence(based_on: list[str], strength: str = "detailed") -> UserEvidenceItem:
    return UserEvidenceItem.model_validate(
        {
            "kind": "skill",
            "name": "Docker",
            "statement": "I shipped every service with Docker",
            "strength": strength,
            "based_on": based_on,
        }
    )


def test_right_labels_pass_untouched():
    diff = make_diff(
        language_levels=[LanguageLevelEdit(label="E3", language="en", name="English", cefr="C1")],
        ongoing_confirmed=["E1"],
        jobs_ended=[JobEnded(label="E1", last_month="2026-10")],
        evidence_added=[_evidence(["E1", "E5"])],
    )

    check = check_labels(diff, ACTIVE)

    assert check.diff == diff
    assert check.not_applied == []


def test_an_ended_job_cannot_be_confirmed_as_ongoing_or_closed_again():
    diff = make_diff(
        ongoing_confirmed=["E1", "E2"], jobs_ended=[JobEnded(label="E2", last_month="2022-02")]
    )

    check = check_labels(diff, ACTIVE)

    assert check.diff.ongoing_confirmed == ["E1"]
    assert check.diff.jobs_ended == []
    assert len(check.not_applied) == 2
    # The user never sees labels: a message names the item (C4 session, 2026-12-16).
    assert check.not_applied == [
        "Still working at QA at Example: it is not an ongoing job of yours.",
        "QA at Example ended: it is not an ongoing job of yours.",
    ]


def test_a_label_that_is_not_active_is_taken_out_and_the_rest_stays():
    diff = make_diff(constraints={"country": "AR"}, ongoing_confirmed=["E9"])

    check = check_labels(diff, ACTIVE)

    assert check.diff.ongoing_confirmed == []
    assert check.diff.constraints.country == "AR"
    assert check.not_applied == [
        "Still working at an item no longer in your profile: it is not an ongoing job of yours."
    ]


def test_a_level_for_another_language_or_a_non_language_is_taken_out():
    diff = make_diff(
        language_levels=[
            LanguageLevelEdit(label="E3", language="pt", name="Portuguese", cefr="B1"),
            LanguageLevelEdit(label="E1", language="en", name="English", cefr="C1"),
        ]
    )

    check = check_labels(diff, ACTIVE)

    assert check.diff.language_levels == []
    assert check.not_applied == [
        "Level B1: English is not Portuguese.",
        "Level C1: E1 is not one of your languages.",
    ]


def test_a_new_language_the_profile_already_has_goes_to_its_item():
    diff = make_diff(
        language_levels=[
            LanguageLevelEdit(label="", language="en", name="English", cefr="C1"),
            LanguageLevelEdit(label="", language="pt", name="Portuguese", cefr="B1"),
        ]
    )

    check = check_labels(diff, ACTIVE)

    assert [(e.label, e.language) for e in check.diff.language_levels] == [("E3", "en"), ("", "pt")]
    assert check.not_applied == []


def test_added_evidence_rests_only_on_jobs_studies_or_projects():
    diff = make_diff(evidence_added=[_evidence(["E1", "E4"]), _evidence(["E8"]), _evidence([])])

    check = check_labels(diff, ACTIVE)

    assert check.diff.evidence_added == [_evidence([])]
    assert check.not_applied == [
        "Docker: Jest is not a job, study or project of yours.",
        "Docker: an item no longer in your profile is not a job, study or project of yours.",
    ]


def test_where_they_used_it_makes_an_added_skill_shown_in_use():
    # "Python lo usé en Publicis" answers the common-gaps question "where did you use it?".
    diff = make_diff(evidence_added=[_evidence(["E1"], "mention")])

    check = check_labels(diff, ACTIVE)

    assert check.diff.evidence_added == [_evidence(["E1"], "detailed")]


def test_a_level_they_call_basic_stays_weak_and_nothing_to_rest_on_stays_a_mention():
    diff = make_diff(evidence_added=[_evidence(["E1"], "weak"), _evidence([], "mention")])

    check = check_labels(diff, ACTIVE)

    assert check.diff.evidence_added == [_evidence(["E1"], "weak"), _evidence([], "mention")]
