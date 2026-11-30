"""Applying the field part of an `update_profile` diff, and what its preview shows."""

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from src.app.profile.diff import (
    ProfileBlocks,
    apply_field_changes,
    describe_value,
    drop_invalid_fields,
    field_changes,
)
from src.llm.tasks import LLM_TASKS
from src.models.profile import Constraints, Exclusions, Preferences, WritingStyle
from src.models.profile_update import ProfileDiff
from tests.factories import make_diff

CURRENT = ProfileBlocks(
    constraints=Constraints(country="AR", accepted_modalities=["remote"]),
    preferences=Preferences(target_roles=["Frontend Engineer"], preferred_stack=["React"]),
    exclusions=Exclusions(),
    writing_style=WritingStyle(),
)


def test_fields_not_mentioned_keep_their_value():
    after = apply_field_changes(CURRENT, make_diff(constraints={"citizenships": ["IT"]}))

    assert after.constraints.citizenships == ["IT"]
    assert after.constraints.country == "AR"
    assert after.preferences == CURRENT.preferences


def test_a_list_is_replaced_whole_and_an_empty_list_is_a_confirmed_answer():
    diff = make_diff(
        preferences={"preferred_stack": ["React", "Go"]},
        constraints={"work_authorizations": []},
    )

    after = apply_field_changes(CURRENT, diff)

    assert after.preferences.preferred_stack == ["React", "Go"]
    assert after.constraints.work_authorizations == []  # answered: none besides the country


def test_a_result_the_profile_would_reject_is_rejected():
    with pytest.raises(ValidationError):
        apply_field_changes(CURRENT, make_diff(writing_style={"notes": "x" * 501}))


def test_the_preview_lists_only_real_changes():
    diff = make_diff(
        constraints={"country": "AR", "visa_sponsorship_needed": False},  # AR is not new
        preferences={"min_salary": {"amount": 3000, "currency": "USD", "period": "month"}},
    )

    changes = field_changes(CURRENT, apply_field_changes(CURRENT, diff))

    assert [(c.field, describe_value(c.before), describe_value(c.after)) for c in changes] == [
        ("constraints.visa_sponsorship_needed", "not set", "no"),
        ("preferences.min_salary", "not set", "3000 USD per month"),
    ]


def test_never_asked_reads_differently_from_confirmed_empty():
    assert describe_value(None) == "not set"
    assert describe_value([]) == "none"


@pytest.mark.parametrize(
    ("part", "value"),
    [
        ("country", "Argentina"),
        ("citizenships", ["ARG"]),
        ("work_authorizations", ["European Union"]),
        ("country", "UK"),  # two capital letters, but the ISO code is GB
        ("citizenships", ["XX"]),
    ],
)
def test_country_fields_accept_only_iso_codes(part: str, value: Any):
    with pytest.raises(ValidationError):
        make_diff(constraints={part: value})


def test_country_codes_are_normalized_and_eu_is_a_valid_authorization():
    diff = make_diff(constraints={"country": " ar ", "work_authorizations": ["ar", "eu"]})

    assert diff.constraints.country == "AR"
    assert diff.constraints.work_authorizations == ["AR", "EU"]


def test_a_job_ends_on_a_real_month():
    with pytest.raises(ValidationError):
        make_diff(jobs_ended=[{"label": "E3", "last_month": "2024-13"}])


def _objects(schema: dict[str, Any]) -> list[dict[str, Any]]:
    found = [schema] if schema.get("type") == "object" else []
    for value in schema.values():
        if isinstance(value, dict):
            found += _objects(value)
        elif isinstance(value, list):
            found += [o for item in value if isinstance(item, dict) for o in _objects(item)]
    return found


@pytest.mark.parametrize(
    "model", [task.output_schema for task in LLM_TASKS.values()] + [ProfileDiff]
)
def test_the_llm_schema_has_every_field_required_as_strict_output_demands(
    model: type[BaseModel],
):
    for obj in _objects(model.model_json_schema()):
        assert set(obj.get("required", [])) == set(obj["properties"]), obj.get("title")


def test_a_value_the_profile_rejects_is_dropped_and_the_rest_stays():
    diff = make_diff(
        constraints={"country": "UY", "max_commute_km": -5},
        writing_style={"notes": "x" * 501, "tone": "casual"},
    )

    kept, dropped = drop_invalid_fields(CURRENT, diff)

    assert dropped == [
        "constraints.max_commute_km: not a valid value",
        "writing_style.notes: not a valid value",
    ]
    after = apply_field_changes(CURRENT, kept)  # no longer raises
    assert after.constraints.country == "UY"
    assert after.constraints.max_commute_km is None
    assert after.writing_style.tone == "casual"
