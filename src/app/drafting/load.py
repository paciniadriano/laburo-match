"""What a draft is written from, loaded for one user and one job.

The requirement levels come from `level_job`, the computation behind the card's band and the
`explain_match` table, so the draft never argues a fit the card contradicts. Its LLM answers
are cached by the verdict the caller has just made current, so this normally calls no model.
The letters the user corrected and sent for other jobs come along as style examples, as they
sent them when they pasted them back: their corrections show their voice better than any rule
they could write. What they added by hand to their latest sent letters also tells their habits
(`habits`), which the form rules then allow.
"""

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.drafting.inputs import DraftContext, draft_context
from src.app.drafting.sent import hand_written, letter_as_sent, sign_off_as_sent
from src.app.drafting.store import approved_drafts, sent_letters
from src.app.jobs.extraction import extract_job_facts
from src.app.matching.job_match import level_job
from src.app.profile.store import active_cv_text, stored_suggestions
from src.config.constants import (
    LETTER_FEEDBACK_MAX_WORDS,
    LETTER_LEARNED_FROM,
    LETTER_LEARNED_MARGIN,
    LETTER_MAX_WORDS,
    MAX_STYLE_EXAMPLES,
)
from src.db.models import Evidence, Job, Profile
from src.models.profile import WritingStyle


def sign_off_in(letters: Sequence[tuple[str, dict[str, Any]]], language: str) -> str:
    """The sign-off of the user's newest corrected letter in the posting's language that shows
    one, or "". Given to the writer as a fact of their style, as the signature is: read from an
    example, it was taken only about half the time (drafts eval, 2026-12-09)."""
    sign_offs = (sign_off_as_sent(stored) for lang, stored in letters if lang == language)
    return next((sign_off for sign_off in sign_offs if sign_off), "")


def letter_cap(sent_words: Sequence[int], from_feedback: bool) -> int:
    """The most words this letter may have.

    A version written from the user's feedback gets only the safety cap: they asked for its
    length and read it as it is. Otherwise the length follows the letters they sent: the median
    of the latest ones plus a margin (a median, so one long letter does not move it alone), and
    `LETTER_MAX_WORDS` until they have sent one."""
    if from_feedback:
        return LETTER_FEEDBACK_MAX_WORDS
    if not sent_words:
        return LETTER_MAX_WORDS
    learned = math.ceil(statistics.median(sent_words) * LETTER_LEARNED_MARGIN)
    return min(learned, LETTER_FEEDBACK_MAX_WORDS)


@dataclass(frozen=True)
class DraftInputs:
    context: DraftContext
    style: WritingStyle
    apply_email: str  # only when the posting states it, verified at extraction


async def load_draft_inputs(
    session: AsyncSession,
    user_id: UUID,
    job: Job,
    evidence: Sequence[Evidence],
    today: date,
    from_feedback: bool = False,  # a version after the first: written from the user's request
) -> DraftInputs:
    extracted = await extract_job_facts(session, job)
    levelled = await level_job(session, user_id, job, extracted, evidence, today)
    profile = await session.get(Profile, user_id)
    style = WritingStyle.model_validate(profile.writing_style if profile else {})
    reading = await stored_suggestions(session, user_id)
    approved = await approved_drafts(session, user_id, job.id, job.language, MAX_STYLE_EXAMPLES)
    latest_sent = await sent_letters(session, user_id, job.id, LETTER_LEARNED_FROM)
    # counted as the length check counts its words
    sent = [len(letter_as_sent(stored).split()) for stored in latest_sent]
    context = draft_context(
        job,
        extracted.facts.requirements,
        levelled.atoms,
        levelled.levels,
        evidence,
        style,
        await active_cv_text(session, user_id),
        reading.cv_language if reading else "",
        today,
        [letter_as_sent(stored) for _, stored in approved],
        sign_off_in(approved, job.language),
        letter_cap(sent, from_feedback),
        [pair for stored in latest_sent if (pair := hand_written(stored))],
    )
    return DraftInputs(context, style, extracted.facts.apply_email)
