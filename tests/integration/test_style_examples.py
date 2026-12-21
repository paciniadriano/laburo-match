"""The letters the writer reads as style examples: the user's drafts of jobs they applied to that
went through feedback or that they changed by hand and pasted back, the posting's language
first, then the newest; never one sent as written, never this job's, never another user's.
And the letters whose length the next one takes: every letter sent, corrected or not, the
latest decisions first, as the user sent them. What they added by hand to those letters gives
their habits; a letter only corrected through feedback gives none."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.drafting.habits import habits_of
from src.app.drafting.letter import letter_text
from src.app.drafting.load import sign_off_in
from src.app.drafting.sent import hand_written, letter_as_sent
from src.app.drafting.store import approved_drafts, sent_letters
from src.db.models import Decision, Draft, Job, User
from src.models.drafting import DraftContent, Paragraph, Sentence

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


async def _drafted(
    session: AsyncSession,
    user_id: UUID,
    letter: str,
    *,
    language: str = "en",
    version: int = 2,  # corrected once by the user's feedback
    days_ago: int = 0,
    status: str = "applied",
) -> UUID:
    """A job in `language` with the user's finished draft (`letter`) and their decision."""
    job = Job(
        source="getonbrd",
        external_id=f"job-{uuid4()}",
        title="Frontend Engineer",
        language=language,
        raw_text="React",
        content_hash="h",
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    session.add(job)
    await session.flush()
    content = DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=[Sentence(text=letter, evidence_ids=[], gap="")])],
        answers=[],
        summary=[],
    )
    session.add_all(
        [
            Draft(
                user_id=user_id,
                job_id=job.id,
                version=version,
                status="done",
                content={"content": content.model_dump(mode="json"), "checklist": []},
                created_at=NOW,
                updated_at=NOW - timedelta(days=days_ago),
            ),
            Decision(user_id=user_id, job_id=job.id, status=status, created_at=NOW, updated_at=NOW),
        ]
    )
    await session.flush()
    return job.id


async def _letters(session: AsyncSession, user_id: UUID, job_id: UUID, limit: int) -> list[str]:
    approved = await approved_drafts(session, user_id, job_id, "en", limit)
    return [letter_text(DraftContent.model_validate(stored["content"])) for _, stored in approved]


async def test_corrected_letters_the_postings_language_first_then_the_newest(
    session: AsyncSession, user_id: UUID
):
    await _drafted(session, user_id, "Spanish", language="es", days_ago=0)
    await _drafted(session, user_id, "English, sent as written", version=1, days_ago=0)
    await _drafted(session, user_id, "English, newest", days_ago=1)
    await _drafted(session, user_id, "English, older", version=3, days_ago=9)

    assert await _letters(session, user_id, uuid4(), limit=4) == [
        "English, newest",
        "English, older",
        "Spanish",
    ]
    assert await _letters(session, user_id, uuid4(), limit=2) == [
        "English, newest",
        "English, older",
    ]


async def test_only_finished_drafts_of_jobs_applied_to_and_never_this_jobs(
    session: AsyncSession, user_id: UUID
):
    this_job = await _drafted(session, user_id, "This job, applied before")
    await _drafted(session, user_id, "Saved, not sent", status="saved")
    await _drafted(session, user_id, "Archived", status="archived")
    never_finished = await _drafted(session, user_id, "Never finished")
    draft = await session.scalar(select(Draft).where(Draft.job_id == never_finished))
    assert draft is not None
    draft.content = {}
    await _drafted(session, user_id, "Sent")

    assert await _letters(session, user_id, this_job, limit=5) == ["Sent"]


async def test_another_users_letters_are_never_read(session: AsyncSession, user_id: UUID):
    other = User(id=uuid4(), external_id="someone-else")
    session.add(other)
    await session.flush()
    await _drafted(session, other.id, "Someone else's letter")
    await _drafted(session, user_id, "Mine")

    assert await _letters(session, user_id, uuid4(), limit=5) == ["Mine"]
    assert await _letters(session, other.id, uuid4(), limit=5) == ["Someone else's letter"]


async def test_the_length_comes_from_every_letter_sent_the_latest_decisions_first(
    session: AsyncSession, user_id: UUID
):
    this_job = await _drafted(session, user_id, "This job")
    await _drafted(session, user_id, "Sent as written", version=1)
    await _drafted(session, user_id, "Corrected")
    await _drafted(session, user_id, "Only saved", status="saved")
    oldest = await _drafted(session, user_id, "Applied long ago")
    decision = await session.get(Decision, (user_id, oldest))
    assert decision is not None
    decision.updated_at = NOW - timedelta(days=30)
    await session.flush()

    async def sent(limit: int) -> list[str]:
        stored = await sent_letters(session, user_id, this_job, limit)
        return [letter_text(DraftContent.model_validate(s["content"])) for s in stored]

    # Both of the same day come first, in either order; the one applied long ago last.
    latest = await sent(3)
    assert set(latest[:2]) == {"Sent as written", "Corrected"}
    assert latest[2] == "Applied long ago"
    assert len(await sent(2)) == 2


def test_the_sign_off_comes_from_the_newest_corrected_letter_in_the_postings_language():
    def letter(sign_off: str) -> dict[str, Any]:
        content = DraftContent(
            greeting="", letter=[], sign_off=sign_off, signature="Ana", answers=[], summary=[]
        )
        return {"content": content.model_dump(mode="json")}

    edited_without_one = {**letter("Saludos"), "sent_letter": "Hola,\n\nGracias.\n\nAna Gómez"}
    letters = [
        ("es", edited_without_one),  # the signature changed: no sign-off can be read
        ("es", letter("Muchas gracias")),
        ("en", letter(" Thank you for your time, ")),
    ]

    assert sign_off_in(letters, "en") == "Thank you for your time,"
    assert sign_off_in(letters, "es") == "Muchas gracias"  # the next one that shows one
    assert sign_off_in(letters, "pt") == ""  # another language gives no words


async def test_a_letter_sent_as_written_and_then_pasted_back_changed_is_a_style_example(
    session: AsyncSession, user_id: UUID
):
    job_id = await _drafted(session, user_id, "As written", version=1)
    draft = await session.scalar(select(Draft).where(Draft.job_id == job_id))
    assert draft is not None
    draft.content = {**draft.content, "sent_letter": "As I sent it"}
    await session.flush()

    approved = await approved_drafts(session, user_id, uuid4(), "en", 5)
    assert [letter_as_sent(stored) for _, stored in approved] == ["As I sent it"]
    assert [letter_as_sent(s) for s in await sent_letters(session, user_id, uuid4(), 5)] == [
        "As I sent it"
    ]


async def test_habits_come_from_what_they_added_by_hand_to_their_latest_sent_letters(
    session: AsyncSession, user_id: UUID
):
    # The model left a banned phrase in a letter corrected through feedback, sent as it was.
    await _drafted(session, user_id, "I am passionate about design.")
    by_hand = await _drafted(session, user_id, "I built the checkout.", version=1)
    draft = await session.scalar(select(Draft).where(Draft.job_id == by_hand))
    assert draft is not None
    draft.content = {
        **draft.content,
        "sent_letter": "I built the checkout; it is a team player win.",
    }
    await session.flush()

    stored = await sent_letters(session, user_id, uuid4(), 3)
    habits = habits_of([], [pair for s in stored if (pair := hand_written(s))], [])

    assert habits.phrases == ("team player",)
    assert habits.semicolons
