"""`update_profile` preview step on the seeded sample profile (AR, remote, frontend roles).

Sample labels used here: E1 the ongoing Nimbus job, E2 an ended job, E22 a vague Docker
mention, E30 English (C1).
"""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.store import ensure_profile, ensure_user
from src.core.errors import ProfileChangedError
from src.db.models import Profile, ProfileChange
from src.models.profile_update import LanguageLevelEdit, UserEvidenceItem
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
        "English (E30): level C2, confirmed by you",
        "Senior Frontend Engineer at Nimbus Logistics (E1): you still work there",
        "New skill Docker, used at Senior Frontend Engineer at Nimbus Logistics (E1): "
        '"I containerized every service at Nimbus"',
    ]
    (stored,) = await _pending(session, user_id)
    assert str(stored.id) == result.change_id
    profile = await session.get(Profile, user_id, populate_existing=True)
    assert profile is not None
    assert stored.base_profile_version == profile.profile_version == version_before
    assert profile.preferences["target_roles"] == ROLES[:2]  # untouched until applied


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
    assert result.not_applied == ["Still working at E2: E2 is not an ongoing job."]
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
