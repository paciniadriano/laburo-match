"""`update_profile` apply step on the seeded sample profile (AR, remote, frontend roles).

Sample labels used here: E1 the ongoing Nimbus job, E30 English (C1). Labels E1...E31 are
taken, so the first new item is E32.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import bump_profile_version, ensure_profile, ensure_user
from src.core import clock
from src.core.errors import NoPendingChangeError, ProfileChangedError
from src.db.models import Evidence, Profile, ProfileChange
from src.models.cv_profile import Strength
from src.models.profile_update import (
    EducationStatusEdit,
    JobEnded,
    LanguageLevelEdit,
    ProfileDiff,
    UserEvidenceItem,
)
from src.tools.update_profile import apply_profile_change_tool, preview_profile_change_tool
from tests.factories import make_diff
from tests.fakes.fake_llm import FakeLLM

TASK = "profile_update_parse"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
ROLES = ["Frontend Engineer", "Full-Stack Developer", "React Developer"]


async def _preview(session: AsyncSession, user_id: UUID, fake: FakeLLM, diff: ProfileDiff) -> str:
    fake.script(TASK, diff)
    result = await preview_profile_change_tool(session, user_id, "the user's answer")
    assert result.status == "preview"
    return result.change_id


async def _profile(session: AsyncSession, user_id: UUID) -> Profile:
    profile = await session.get(Profile, user_id, populate_existing=True)
    assert profile is not None
    return profile


async def _row(session: AsyncSession, user_id: UUID, label: str) -> Evidence:
    row = await session.scalar(
        select(Evidence)
        .where(Evidence.user_id == user_id, Evidence.label == label)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def test_applying_saves_fields_and_evidence_and_bumps_the_version(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    english_hash = (await _row(session, user_id, "E30")).content_hash
    with clock.freeze(NOW):
        change_id = await _preview(
            session,
            user_id,
            fake_llm,
            make_diff(
                preferences={"target_roles": ROLES},
                language_levels=[
                    LanguageLevelEdit(label="E30", language="en", name="English", cefr="C2"),
                    LanguageLevelEdit(label="", language="it", name="Italian", cefr="A2"),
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
        version_before = (await _profile(session, user_id)).profile_version

        result = await apply_profile_change_tool(session, user_id, change_id)

    assert result.status == "applied"
    assert result.is_complete and result.missing_required_fields == []
    assert result.earlier_results_stale is False  # the sample user never searched
    profile = await _profile(session, user_id)
    assert profile.preferences["target_roles"] == ROLES
    assert profile.profile_version == version_before + 1
    change = await session.get(ProfileChange, UUID(change_id))
    assert change is not None and change.status == "applied"

    english = await _row(session, user_id, "E30")
    assert (english.cefr, english.level_source) == ("C2", "user_confirmed")
    assert english.content_hash != english_hash  # matching caches see the new level
    assert (await _row(session, user_id, "E1")).counted_until is None
    italian = await _row(session, user_id, "E32")
    assert (italian.kind, italian.name, italian.cefr, italian.source) == (
        "language",
        "Italian",
        "A2",
        "user",
    )
    docker = await _row(session, user_id, "E33")
    assert (docker.source, docker.based_on, docker.quote, docker.cv_file_id) == (
        "user",
        ["E1"],
        "I containerized every service at Nimbus",
        None,
    )


async def test_an_ended_job_gets_its_period_closed_and_the_cv_update_said(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    with clock.freeze(NOW):
        change_id = await _preview(
            session,
            user_id,
            fake_llm,
            make_diff(jobs_ended=[JobEnded(label="E1", last_month="2025-12")]),
        )
        result = await apply_profile_change_tool(session, user_id, change_id)

    nimbus = await _row(session, user_id, "E1")
    assert nimbus.periods == [["2022-03-01", "2026-01-01"]]  # through Dec 2025
    assert nimbus.counted_until is None
    assert result.cv_updates == [
        f'"{nimbus.name}": you told me it ended in 2025-12. If your CV still says it is '
        "ongoing, write the end date."
    ]
    assert "cv_updates" in result.next_step_hint


async def test_a_study_outcome_is_saved_and_changes_the_items_hash(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    before = await _row(session, user_id, "E28")  # the sample's degree, stored as completed
    assert before.education_status == "completed"
    hash_before = before.content_hash
    with clock.freeze(NOW):
        change_id = await _preview(
            session,
            user_id,
            fake_llm,
            make_diff(education_status=[EducationStatusEdit(label="E28", status="incomplete")]),
        )
        await apply_profile_change_tool(session, user_id, change_id)

    degree = await _row(session, user_id, "E28")
    assert degree.education_status == "incomplete"
    assert degree.content_hash != hash_before  # cached matching results notice it


async def test_a_change_applies_once(session: AsyncSession, user_id: UUID, fake_llm: FakeLLM):
    with clock.freeze(NOW):
        change_id = await _preview(
            session, user_id, fake_llm, make_diff(preferences={"target_roles": ROLES})
        )
        await apply_profile_change_tool(session, user_id, change_id)

        with pytest.raises(NoPendingChangeError):
            await apply_profile_change_tool(session, user_id, change_id)


async def test_a_superseded_preview_cannot_apply(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    with clock.freeze(NOW):
        first = await _preview(
            session, user_id, fake_llm, make_diff(preferences={"target_roles": ROLES})
        )
        await _preview(session, user_id, fake_llm, make_diff(constraints={"country": "UY"}))

        with pytest.raises(NoPendingChangeError):
            await apply_profile_change_tool(session, user_id, first)


async def test_an_expired_preview_cannot_apply(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    with clock.freeze(NOW):
        change_id = await _preview(
            session, user_id, fake_llm, make_diff(preferences={"target_roles": ROLES})
        )

    with clock.freeze(NOW + timedelta(minutes=61)), pytest.raises(NoPendingChangeError):
        await apply_profile_change_tool(session, user_id, change_id)


async def test_a_stale_preview_is_rejected_and_changes_nothing(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    with clock.freeze(NOW):
        change_id = await _preview(
            session,
            user_id,
            fake_llm,
            make_diff(preferences={"target_roles": ROLES}, ongoing_confirmed=["E1"]),
        )
        await bump_profile_version(session, user_id)  # a new CV arrived after the preview

        with pytest.raises(ProfileChangedError):
            await apply_profile_change_tool(session, user_id, change_id)

    assert (await _profile(session, user_id)).preferences["target_roles"] == ROLES[:2]


@pytest.mark.parametrize("change_id", ["", "3", "not-a-uuid"])
async def test_a_malformed_change_id_is_no_pending_change(
    session: AsyncSession, user_id: UUID, change_id: str
):
    with pytest.raises(NoPendingChangeError):
        await apply_profile_change_tool(session, user_id, change_id)


async def test_another_users_change_id_does_not_exist_for_you(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    other = await ensure_user(session, "bea")
    await ensure_profile(session, other)
    with clock.freeze(NOW):
        theirs = await _preview(session, other, fake_llm, make_diff(constraints={"country": "UY"}))

        with pytest.raises(NoPendingChangeError):
            await apply_profile_change_tool(session, user_id, theirs)

    change = await session.get(ProfileChange, UUID(theirs))
    assert change is not None and change.status == "pending"
    assert (await _profile(session, user_id)).constraints["country"] == "AR"


async def test_two_yes_at_once_apply_the_change_once(
    committed_sessions: async_sessionmaker[AsyncSession], fake_llm: FakeLLM
):
    async with committed_sessions() as setup, setup.begin():
        user_id = await ensure_user(setup, "ana")
        await ensure_profile(setup, user_id)
        change_id = await _preview(
            setup, user_id, fake_llm, make_diff(preferences={"target_roles": ROLES})
        )

    async with committed_sessions() as first, committed_sessions() as second:
        await apply_profile_change_tool(first, user_id, change_id)  # holds the change row
        waiting = asyncio.create_task(apply_profile_change_tool(second, user_id, change_id))
        await asyncio.sleep(0.2)
        assert not waiting.done()

        await first.commit()
        with pytest.raises(NoPendingChangeError):
            await waiting

    async with committed_sessions() as check:
        profile = await check.get(Profile, user_id)
        assert profile is not None and profile.profile_version == 2  # one apply, one bump


async def test_an_about_me_is_kept_word_for_word_and_a_new_one_replaces_it(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    first = "Hace más de 40 años que armo sitios y me interesan los productos simples."
    second = "Armo sitios y me interesa enseñar."
    with clock.freeze(NOW):
        fake_llm.script(TASK, make_diff(about=first))
        preview = await preview_profile_change_tool(session, user_id, f"Mi about: {first}")
        assert f'About me: "{first}"' in preview.evidence_changes
        # Its years are the user's: one note, and the text is still saved as written.
        assert any("says 40 years" in note for note in preview.notes)
        await apply_profile_change_tool(session, user_id, preview.change_id)

        fake_llm.script(TASK, make_diff(about=second))
        replaced = await preview_profile_change_tool(session, user_id, f"Cambiá mi about: {second}")
        assert not any("years" in note for note in replaced.notes)
        await apply_profile_change_tool(session, user_id, replaced.change_id)

    about = (
        await session.scalars(
            select(Evidence)
            .where(Evidence.user_id == user_id, Evidence.kind == "about")
            .order_by(Evidence.label)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert [(row.label, row.quote, row.active) for row in about] == [
        ("E32", first, False),
        ("E33", second, True),
    ]


def _told(name: str, statement: str, strength: Strength = "detailed") -> UserEvidenceItem:
    return UserEvidenceItem(
        kind="skill", name=name, statement=statement, strength=strength, based_on=["E1"]
    )


async def test_a_skill_told_again_joins_what_the_user_told_before(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    """One told row per skill: told across two answers, Docker stays E32 with both statements."""
    with clock.freeze(NOW):
        first = await _preview(
            session, user_id, fake_llm, make_diff(evidence_added=[_told("Docker", "A little")])
        )
        await apply_profile_change_tool(session, user_id, first)
        again = await _preview(
            session,
            user_id,
            fake_llm,
            make_diff(evidence_added=[_told("docker", "I containerized every service at Nimbus")]),
        )
        await apply_profile_change_tool(session, user_id, again)

    docker = await _row(session, user_id, "E32")
    assert docker.active and docker.quote.splitlines() == [
        "A little",
        "I containerized every service at Nimbus",
    ]
    told = await session.scalars(
        select(Evidence).where(
            Evidence.user_id == user_id, Evidence.source == "user", Evidence.active
        )
    )
    assert [row.label for row in told if row.name.lower() == "docker"] == ["E32"]


async def test_saving_a_told_skill_points_once_at_the_cv_review(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    """What the user tells job by job is often what their CV took for granted; a basic one
    would not go in a CV, and a change of fields has nothing for it."""
    with clock.freeze(NOW):
        told = await _preview(
            session, user_id, fake_llm, make_diff(evidence_added=[_told("Git", "Every day")])
        )
        told_result = await apply_profile_change_tool(session, user_id, told)
        basic = await _preview(
            session,
            user_id,
            fake_llm,
            make_diff(evidence_added=[_told("Go", "A course", strength="weak")]),
        )
        basic_result = await apply_profile_change_tool(session, user_id, basic)

    assert "'how can I improve my CV?' gathers what they tell" in told_result.next_step_hint
    assert "Once per conversation" in told_result.next_step_hint
    assert "how can I improve my CV" not in basic_result.next_step_hint
