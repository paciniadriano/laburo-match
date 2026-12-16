"""`update_profile` preview step on the seeded sample profile (AR, remote, frontend roles).

Sample labels used here: E1 the ongoing Nimbus job, E2 an ended job, E22 a vague Docker
mention, E30 English (C1).
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.store import ensure_profile, ensure_user
from src.config.constants import PROFILE_CHANGE_TTL_MINUTES
from src.core import clock
from src.core.errors import ProfileChangedError
from src.db.models import Profile, ProfileChange
from src.models.profile_update import EducationStatusEdit, LanguageLevelEdit, UserEvidenceItem
from src.tools import update_profile as tool_module
from src.tools.update_profile import preview_profile_change_tool
from tests.factories import make_diff
from tests.fakes.fake_llm import FakeLLM

TASK = "profile_update_parse"
ROLES = ["Frontend Engineer", "Full-Stack Developer", "React Developer"]


async def _pending(session: AsyncSession, user_id: UUID) -> list[ProfileChange]:
    rows = await session.scalars(
        select(ProfileChange).where(
            ProfileChange.user_id == user_id, ProfileChange.status == "pending"
        )
    )
    return list(rows)


async def test_a_preview_shows_the_change_and_writes_nothing_to_the_profile(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    seeded = await session.get(Profile, user_id)
    assert seeded is not None
    version_before = seeded.profile_version
    fake_llm.script(
        TASK,
        make_diff(
            preferences={"target_roles": ROLES},
            language_levels=[
                LanguageLevelEdit(label="E30", language="en", name="English", cefr="C2")
            ],
            ongoing_confirmed=["E1"],
            evidence_added=[
                UserEvidenceItem(
                    kind="skill",
                    name="Docker",
                    statement="I containerized every service at Nimbus",
                    strength="detailed",
                    based_on=["E1"],
                )
            ],
        ),
    )

    result = await preview_profile_change_tool(
        session, user_id, "add React Developer; English is native; still at Nimbus; Docker..."
    )

    assert result.status == "preview"
    assert [(c.field, c.before, c.after) for c in result.changes] == [
        (
            "preferences.target_roles",
            "Frontend Engineer, Full-Stack Developer",
            "Frontend Engineer, Full-Stack Developer, React Developer",
        )
    ]
    assert result.evidence_changes == [
        "English: level C2, confirmed by you",
        "Senior Frontend Engineer at Nimbus Logistics: you still work there",
        "New skill Docker, used at Senior Frontend Engineer at Nimbus Logistics: "
        '"I containerized every service at Nimbus"',
    ]
    (stored,) = await _pending(session, user_id)
    assert str(stored.id) == result.change_id
    profile = await session.get(Profile, user_id, populate_existing=True)
    assert profile is not None
    assert stored.base_profile_version == profile.profile_version == version_before
    assert profile.preferences["target_roles"] == ROLES[:2]  # untouched until applied


async def test_more_than_five_roles_preview_with_a_note_on_which_are_searched(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    roles = ["Frontend", "Backend", "Full-Stack", "Mobile", "QA", "AI Engineer"]
    fake_llm.script(TASK, make_diff(preferences={"target_roles": roles}))

    result = await preview_profile_change_tool(session, user_id, "add AI Engineer")

    assert result.status == "preview"
    assert any("first 5" in note and "AI Engineer" in note for note in result.notes)


async def test_the_model_sees_the_current_profile_and_the_request(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    fake_llm.script(TASK, make_diff(preferences={"target_roles": ROLES}))

    await preview_profile_change_tool(session, user_id, "add React Developer")

    (call,) = fake_llm.calls_for(TASK)
    content = call.messages[-1][1]
    assert '"target_roles":["Frontend Engineer","Full-Stack Developer"]' in content
    assert "E1 experience: Senior Frontend Engineer at Nimbus Logistics (ongoing)" in content
    assert "<request>\nadd React Developer\n</request>" in content


async def test_a_wrong_label_is_reported_and_the_rest_still_previews(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    fake_llm.script(TASK, make_diff(constraints={"citizenships": []}, ongoing_confirmed=["E2"]))

    result = await preview_profile_change_tool(session, user_id, "still at Pampa, no passports")

    assert result.status == "preview"
    assert [c.field for c in result.changes] == ["constraints.citizenships"]
    assert result.evidence_changes == []
    assert result.not_applied == [
        "Still working at Frontend Developer at Pampa Fintech: it is not an ongoing job of yours."
    ]
    (stored,) = await _pending(session, user_id)
    assert stored.diff["ongoing_confirmed"] == []  # what is stored is the checked diff


async def test_an_answer_that_changes_nothing_stores_no_preview(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    # The model repeats the current country and adds something it could not place.
    fake_llm.script(
        TASK, make_diff(constraints={"country": "AR"}, not_understood=["a dog-friendly office"])
    )

    result = await preview_profile_change_tool(session, user_id, "AR, dog-friendly office")

    assert result.status == "no_changes"
    assert result.not_understood == ["a dog-friendly office"]
    assert await _pending(session, user_id) == []


async def test_an_empty_answer_makes_no_model_call(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    result = await preview_profile_change_tool(session, user_id, "   ")

    assert result.status == "no_changes"
    assert fake_llm.calls == []


async def test_a_profile_that_changed_during_the_model_call_is_not_previewed(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM, monkeypatch: pytest.MonkeyPatch
):
    fake_llm.script(TASK, make_diff(preferences={"target_roles": ROLES}))
    real_parse = tool_module.parse_change

    async def parse_while_a_new_cv_arrives(*args: Any) -> Any:
        await session.execute(
            update(Profile)
            .where(Profile.user_id == user_id)
            .values(profile_version=Profile.profile_version + 1)
        )
        return await real_parse(*args)

    monkeypatch.setattr(tool_module, "parse_change", parse_while_a_new_cv_arrives)

    with pytest.raises(ProfileChangedError):
        await preview_profile_change_tool(session, user_id, "add React Developer")
    assert await _pending(session, user_id) == []


async def test_previews_are_private_to_their_user(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    other = await ensure_user(session, "bea")
    await ensure_profile(session, other)
    fake_llm.script(TASK, make_diff(constraints={"country": "UY"}))
    await preview_profile_change_tool(session, other, "I live in Uruguay")

    fake_llm.script(TASK, make_diff(preferences={"target_roles": ROLES}))
    await preview_profile_change_tool(session, user_id, "add React Developer")

    assert len(await _pending(session, other)) == 1
    assert len(await _pending(session, user_id)) == 1


async def test_a_study_status_on_a_label_that_is_not_a_study_is_reported(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    fake_llm.script(
        TASK,
        make_diff(
            education_status=[
                EducationStatusEdit(label="E28", status="completed"),  # the sample's degree
                EducationStatusEdit(label="E1", status="completed"),  # a job, not a study
            ]
        ),
    )

    result = await preview_profile_change_tool(session, user_id, "I finished my degree")

    assert result.status == "preview"
    assert result.evidence_changes == [
        "Systems Engineering, Universidad Tecnologica Nacional: completed, as you said"
    ]
    assert result.not_applied == [
        "Senior Frontend Engineer at Nimbus Logistics completed: it is not one of your studies."
    ]


# --- a correction is read next to the preview it answers ----------------------------------------
PENDING = "Pending preview (already shown to the user, not saved):"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _last_input(fake_llm: FakeLLM) -> str:
    return fake_llm.calls_for(TASK)[-1].messages[-1][1]


async def test_a_correction_reaches_the_model_with_the_preview_it_answers(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    first = make_diff(
        preferences={"target_roles": ROLES}, constraints={"citizenships": []}, not_understood=["x"]
    )
    fake_llm.script(TASK, first, make_diff(preferences={"seniority": "senior"}))
    with clock.freeze(NOW):
        await preview_profile_change_tool(session, user_id, "roles, and no other passport")
        await preview_profile_change_tool(session, user_id, "the rest is fine, senior")

    content = _last_input(fake_llm)
    pending = content.split(PENDING)[1].split("<request>")[0]
    assert (
        '"target_roles": ["Frontend Engineer", "Full-Stack Developer", "React Developer"]'
        in pending
    )
    assert '"citizenships": []' in pending  # a confirmed empty value is not "unchanged"
    assert "seniority" not in pending and "not_understood" not in pending  # empty parts left out
    assert content.index(PENDING) < content.index("<request>")


async def test_a_first_request_has_no_pending_section(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    fake_llm.script(TASK, make_diff(preferences={"target_roles": ROLES}))

    await preview_profile_change_tool(session, user_id, "add React Developer")

    assert PENDING not in _last_input(fake_llm)


async def test_an_expired_preview_is_not_context(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    fake_llm.script(TASK, make_diff(preferences={"target_roles": ROLES}), make_diff())
    with clock.freeze(NOW):
        await preview_profile_change_tool(session, user_id, "add React Developer")
    with clock.freeze(NOW + timedelta(minutes=PROFILE_CHANGE_TTL_MINUTES + 1)):
        await preview_profile_change_tool(session, user_id, "the rest is fine")

    assert PENDING not in _last_input(fake_llm)


async def test_another_users_preview_is_not_context(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    other = await ensure_user(session, "bea")
    await ensure_profile(session, other)
    fake_llm.script(TASK, make_diff(constraints={"country": "UY"}), make_diff())
    with clock.freeze(NOW):
        await preview_profile_change_tool(session, other, "I live in Uruguay")
        await preview_profile_change_tool(session, user_id, "the rest is fine")

    assert PENDING not in _last_input(fake_llm)
    assert "UY" not in _last_input(fake_llm)


async def test_a_preview_says_whether_the_profile_will_be_complete_once_confirmed(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    # Found in the demo: the preview always said is_complete=false, which only applying set.
    fake_llm.script(TASK, make_diff(preferences={"target_roles": ROLES}))

    result = await preview_profile_change_tool(session, user_id, "add React Developer")

    assert (result.is_complete, result.missing_required_fields) == (True, [])


async def test_a_preview_that_accepts_office_work_with_no_area_says_what_will_be_missing(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    fake_llm.script(TASK, make_diff(constraints={"accepted_modalities": ["remote", "hybrid"]}))

    result = await preview_profile_change_tool(session, user_id, "hybrid is fine too")

    assert result.status == "preview"
    assert (result.is_complete, result.missing_required_fields) == (False, ["office_areas"])
