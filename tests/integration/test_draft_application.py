"""`draft_application` from end to end on the real checkpointer: only for a job the user chose,
a finished draft costs nothing, changes write a new version from the previous draft, a held
draft is turned away, and a failed round of changes keeps what the user had."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.decisions.store import get_decision, upsert_decision
from src.app.drafting.lease import take_lease
from src.app.drafting.run import thread_id
from src.app.drafting.store import ensure_draft
from src.app.profile.store import load_judging_profile
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screening_hash import screening_hash
from src.config.settings import Settings
from src.core import clock
from src.core.errors import (
    ApprovalRequiredError,
    DraftFailedError,
    InvalidInputError,
    JobNoLongerListedError,
)
from src.db.checkpointer import open_checkpointer, setup_checkpointer
from src.db.models import Decision, Draft, Evidence, Job, RunJob
from src.llm import use_backend
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.decisions import DecisionStatus
from src.models.drafting import DraftContent, Paragraph, Sentence
from src.models.requirement_split import AtomGroup, RequirementSplit
from src.tools.draft_application import draft_application_tool
from tests.factories import make_facts, make_requirement, make_restriction, queue_run
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.fake_source import IndexedFakeSource
from tests.fakes.latam_llm import LATAM_BODY
from tests.fakes.progress import HeardProgress

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env_file(None)
Sessions = async_sessionmaker[AsyncSession]
FACTS = make_facts(
    restrictions=[make_restriction()], requirements=[make_requirement(text="React", min_years=3)]
)


def _letter(*texts: str) -> DraftContent:
    sentences = [Sentence(text=text, evidence_ids=[], gap="") for text in texts]
    return DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=sentences)],
        answers=[],
        summary=[],
    )


FIRST = _letter("Hello,", "Thank you.")
SHORTER = _letter("Hello.")


@pytest.fixture
async def saver(test_database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    setup_checkpointer(test_database_url)
    async with open_checkpointer(test_database_url) as saver:
        yield saver


async def _chosen_job(
    sessions: Sessions, status: DecisionStatus | None = "saved"
) -> tuple[UUID, UUID]:
    """(user_id, job_id) of one job judged with the current profile, with that decision."""
    user_id, run_id = await queue_run(sessions, 1, lambda n: LATAM_BODY)
    fake = FakeLLM()
    fake.script("job_extraction", FACTS)
    fake.script(
        "requirement_split",
        RequirementSplit(groups=[AtomGroup(key="r0", combinator="all", atoms=["React"])]),
    )
    fake.script(
        "requirement_linking",
        AtomLinking(
            results=[
                AtomAnswer(atom_id="a1", links=[EvidenceLink(evidence_id="E5", relation="direct")])
            ]
        ),
    )
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
        job_id = await session.scalar(select(RunJob.job_id).where(RunJob.run_id == run_id))
    assert job_id is not None
    with use_backend(fake):
        await screen_round(
            sessions,
            run_id,
            user_id,
            judging,
            screening_hash(judging),
            RoundLimits(30, 1, 10, 300, 0),
            NOW,
        )
    if status is not None:
        async with sessions() as session:
            await upsert_decision(
                session,
                user_id=user_id,
                job_id=job_id,
                status=status,
                reason="",
                eligibility_wrong=False,
                now=NOW,
            )
            await session.commit()
    return user_id, job_id


async def _draft(
    sessions: Sessions, saver: AsyncPostgresSaver, user_id: UUID, job_id: UUID, feedback: str = ""
):  # type: ignore[no-untyped-def]
    with clock.freeze(NOW):
        return await draft_application_tool(
            sessions, [], SETTINGS, saver, user_id, str(job_id), feedback
        )


async def _row(sessions: Sessions, user_id: UUID) -> Draft:
    async with sessions() as session:
        draft = await session.scalar(select(Draft).where(Draft.user_id == user_id))
    assert draft is not None
    return draft


@pytest.mark.parametrize("status", [None, "discarded"])
async def test_a_draft_is_written_only_for_a_job_the_user_chose(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, status: DecisionStatus | None
):
    user_id, job_id = await _chosen_job(committed_sessions, status)

    with pytest.raises(ApprovalRequiredError):
        await _draft(committed_sessions, saver, user_id, job_id)


async def test_a_finished_draft_is_kept_and_costs_nothing_the_second_time(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)

    first = await _draft(committed_sessions, saver, user_id, job_id)
    again = await _draft(committed_sessions, saver, user_id, job_id)  # nothing more scripted

    assert first.status == again.status == "done"
    assert first.letter == again.letter == "Hello, Thank you."
    assert first.checklist[0].startswith("Apply at ") and again.checklist == first.checklist
    row = await _row(committed_sessions, user_id)
    assert (row.version, row.status, row.lease_until) == (1, "done", None)
    thread = RunnableConfig(configurable={"thread_id": thread_id(row.id, 1)})
    assert await saver.aget_tuple(thread) is None  # no CV or posting text left behind


async def test_the_about_me_is_offered_each_time_while_the_profile_has_none(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)

    first = await _draft(committed_sessions, saver, user_id, job_id)
    assert "no 'about me'" in first.next_step_hint
    async with committed_sessions() as session:
        session.add(
            Evidence(
                user_id=user_id,
                label="E99",
                kind="about",
                name="About me",
                normalized_name="about me",
                quote="Armo sitios.",
                strength="detailed",
                source="user",
                content_hash="h",
                periods=[],
                based_on=[],
            )
        )
        await session.commit()

    again = await _draft(committed_sessions, saver, user_id, job_id)
    assert "about me" not in again.next_step_hint.lower()


async def test_until_a_letter_is_sent_the_hint_says_what_sending_one_teaches(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)

    first = await _draft(committed_sessions, saver, user_id, job_id)
    assert "have not sent a letter yet" in first.next_step_hint
    assert "teaches the next ones its length" in first.next_step_hint
    async with committed_sessions() as session:  # a letter sent for another job
        other = Job(
            source="getonbrd",
            external_id="sent-before",
            title="Frontend Engineer",
            raw_text="React",
            content_hash="h",
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
        session.add(other)
        await session.flush()
        content = {"content": FIRST.model_dump(mode="json"), "checklist": []}
        session.add_all(
            [
                Draft(
                    user_id=user_id,
                    job_id=other.id,
                    status="done",
                    content=content,
                    created_at=NOW,
                    updated_at=NOW,
                ),
                Decision(
                    user_id=user_id,
                    job_id=other.id,
                    status="applied",
                    created_at=NOW,
                    updated_at=NOW,
                ),
            ]
        )
        await session.commit()

    again = await _draft(committed_sessions, saver, user_id, job_id)
    assert "have not sent a letter yet" not in again.next_step_hint


async def test_changes_write_a_new_version_from_the_previous_draft(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)
    fake_llm.script("draft_edit", SHORTER)
    await _draft(committed_sessions, saver, user_id, job_id)

    result = await _draft(committed_sessions, saver, user_id, job_id, "Shorter, please")

    assert result.letter == "Hello."
    edit_input = fake_llm.calls_for("draft_edit")[0].messages[-1][1]
    assert "Thank you." in edit_input and "source: user | the draft | Shorter, please" in edit_input
    assert (await _row(committed_sessions, user_id)).version == 2
    # The first version takes the default cap; the user's version, only the safety cap.
    write_input = fake_llm.calls_for("draft_write")[0].messages[-1][1]
    assert "Length: at most 300 words" in write_input
    assert "Length: at most 500 words" in edit_input


async def test_a_draft_another_call_holds_is_in_progress(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    user_id, job_id = await _chosen_job(committed_sessions)
    async with committed_sessions() as session:
        draft = await ensure_draft(session, user_id, job_id, NOW)
        assert await take_lease(session, draft.id, NOW, 115)
        await session.commit()

    result = await _draft(committed_sessions, saver, user_id, job_id)  # strict FakeLLM

    assert result.status == "in_progress" and result.letter == ""


async def test_a_failed_round_of_changes_keeps_the_draft_the_user_had(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)
    fake_llm.script("draft_edit", RuntimeError("provider down"))
    await _draft(committed_sessions, saver, user_id, job_id)

    with pytest.raises(DraftFailedError, match="previous draft is kept"):
        await _draft(committed_sessions, saver, user_id, job_id, "Shorter, please")

    row = await _row(committed_sessions, user_id)
    assert (row.status, row.version, row.lease_until) == ("done", 2, None)
    shown = await _draft(committed_sessions, saver, user_id, job_id)  # no model call
    assert shown.letter == "Hello, Thank you."
    thread = RunnableConfig(configurable={"thread_id": thread_id(row.id, 2)})
    assert await saver.aget_tuple(thread) is None


async def _paste(
    sessions: Sessions, saver: AsyncPostgresSaver, user_id: UUID, job_id: UUID, letter: str
):  # type: ignore[no-untyped-def]
    with clock.freeze(NOW):
        return await draft_application_tool(
            sessions, [], SETTINGS, saver, user_id, str(job_id), sent_letter=letter
        )


async def test_the_letter_the_user_sent_is_kept_as_pasted_with_no_model_call(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)
    await _draft(committed_sessions, saver, user_id, job_id)

    pasted = await _paste(committed_sessions, saver, user_id, job_id, "Hi,\n\nI changed it.")

    assert pasted.status == "done" and pasted.letter == "Hi,\n\nI changed it."
    assert "recorded as applied" in pasted.next_step_hint
    assert await _decision_status(committed_sessions, user_id, job_id) == "applied"  # was saved
    row = await _row(committed_sessions, user_id)
    assert row.content["sent_letter"] == "Hi,\n\nI changed it."
    assert (row.version, row.status, row.lease_until) == (1, "done", None)
    shown = await _draft(committed_sessions, saver, user_id, job_id)  # strict FakeLLM: no call
    assert shown.letter == "Hi,\n\nI changed it." and shown.checklist == pasted.checklist
    assert len(fake_llm.calls_for("draft_write")) == 1


async def _decision_status(sessions: Sessions, user_id: UUID, job_id: UUID) -> str | None:
    async with sessions() as session:
        decision = await get_decision(session, user_id, job_id)
        return decision.status if decision else None


async def test_marking_a_pasted_letters_job_applied_keeps_the_users_reason_and_report(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    """Sending the letter is applying: the host need not call record_decision, and what the
    user said about the job when they saved it stays."""
    user_id, job_id = await _chosen_job(committed_sessions)
    async with committed_sessions() as session:
        await upsert_decision(
            session,
            user_id=user_id,
            job_id=job_id,
            status="saved",
            reason="great team",
            eligibility_wrong=True,
            now=NOW,
        )
        await session.commit()
    fake_llm.script("draft_write", FIRST)
    await _draft(committed_sessions, saver, user_id, job_id)

    await _paste(committed_sessions, saver, user_id, job_id, "Hi, changed.")

    async with committed_sessions() as session:
        decision = await get_decision(session, user_id, job_id)
    assert decision is not None
    assert (decision.status, decision.reason, decision.eligibility_wrong) == (
        "applied",
        "great team",
        True,
    )


async def test_a_letter_is_pasted_only_after_one_was_written_and_never_with_feedback(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    user_id, job_id = await _chosen_job(committed_sessions)

    with pytest.raises(InvalidInputError, match="no finished letter yet"):
        await _paste(committed_sessions, saver, user_id, job_id, "My own letter")
    with pytest.raises(InvalidInputError, match="not both"):
        with clock.freeze(NOW):
            await draft_application_tool(
                committed_sessions, [], SETTINGS, saver, user_id, str(job_id), "Shorter", "Hi"
            )


async def test_a_letter_pasted_while_a_new_version_is_written_is_not_kept(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)
    await _draft(committed_sessions, saver, user_id, job_id)
    async with committed_sessions() as session:
        draft = await ensure_draft(session, user_id, job_id, NOW)
        assert await take_lease(session, draft.id, NOW, 115)  # another call writes a new version
        await session.commit()

    pasted = await _paste(committed_sessions, saver, user_id, job_id, "Hi, changed.")

    assert pasted.status == "in_progress" and "was not kept" in pasted.next_step_hint
    assert "sent_letter" not in (await _row(committed_sessions, user_id)).content


async def test_a_closed_job_shows_only_its_title_and_the_letter_the_user_sent(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    """Two days later Get on Board no longer returns the job: the letter is the user's own,
    the rest is the posting's and is not shown, and nothing is written for it again."""
    user_id, job_id = await _chosen_job(committed_sessions, "applied")
    fake_llm.script("draft_write", FIRST)
    await _draft(committed_sessions, saver, user_id, job_id)
    await _paste(committed_sessions, saver, user_id, job_id, "Hi,\n\nAs I sent it.")
    getonbrd = IndexedFakeSource({"programming": []}, refresh_days=1, max_unseen_hours=24)

    async def closed(feedback: str = ""):  # type: ignore[no-untyped-def]
        with clock.freeze(NOW + timedelta(days=2)):
            return await draft_application_tool(
                committed_sessions, [getonbrd], SETTINGS, saver, user_id, str(job_id), feedback
            )

    shown = await closed()
    assert shown.no_longer_listed and shown.letter == "Hi,\n\nAs I sent it."
    assert (shown.company, shown.checklist, shown.answers) == ("", [], [])
    with pytest.raises(JobNoLongerListedError):
        await closed("Shorter, please")  # strict FakeLLM: no call either


async def test_a_closed_job_without_a_letter_is_reported_as_no_longer_listed(
    committed_sessions: Sessions, saver: AsyncPostgresSaver
):
    user_id, job_id = await _chosen_job(committed_sessions, "applied")
    getonbrd = IndexedFakeSource({"programming": []}, refresh_days=1, max_unseen_hours=24)

    with pytest.raises(JobNoLongerListedError), clock.freeze(NOW + timedelta(days=2)):
        await draft_application_tool(
            committed_sessions, [getonbrd], SETTINGS, saver, user_id, str(job_id)
        )


async def test_each_model_step_is_announced_as_it_starts(
    committed_sessions: Sessions, saver: AsyncPostgresSaver, fake_llm: FakeLLM
):
    user_id, job_id = await _chosen_job(committed_sessions)
    fake_llm.script("draft_write", FIRST)
    fake_llm.script("draft_edit", SHORTER)
    first, second = HeardProgress(), HeardProgress()

    with clock.freeze(NOW):
        await draft_application_tool(
            committed_sessions, [], SETTINGS, saver, user_id, str(job_id), progress=first
        )
        await draft_application_tool(
            committed_sessions,
            [],
            SETTINGS,
            saver,
            user_id,
            str(job_id),
            "Shorter",
            progress=second,
        )

    assert first.reports == [("Writing the letter…", None, None)]  # no count: no frozen 0 %
    assert second.messages == ["Rewriting it with your changes…"]
