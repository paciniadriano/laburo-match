"""What a draft is written from, loaded for one user and one job.

The requirement levels come from `level_job`, the computation behind the card's band and the
`explain_match` table, so the draft never argues a fit the card contradicts. Its LLM answers
are cached by the verdict the caller has just made current, so this normally calls no model.
The letters the user corrected and sent for other jobs come along as style examples: their
corrections show their voice better than any rule they could write.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.drafting.inputs import DraftContext, draft_context
from src.app.drafting.result import letter_text
from src.app.drafting.store import approved_drafts
from src.app.jobs.extraction import extract_job_facts
from src.app.matching.job_match import level_job
from src.app.profile.store import active_cv_text, stored_suggestions
from src.config.constants import MAX_STYLE_EXAMPLES
from src.db.models import Evidence, Job, Profile
from src.models.drafting import DraftContent
from src.models.profile import WritingStyle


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
) -> DraftInputs:
    extracted = await extract_job_facts(session, job)
    levelled = await level_job(session, user_id, job, extracted, evidence, today)
    profile = await session.get(Profile, user_id)
    style = WritingStyle.model_validate(profile.writing_style if profile else {})
    reading = await stored_suggestions(session, user_id)
    approved = await approved_drafts(session, user_id, job.id, job.language, MAX_STYLE_EXAMPLES)
    examples = [letter_text(DraftContent.model_validate(stored["content"])) for stored in approved]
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
        examples,
    )
    return DraftInputs(context, style, extracted.facts.apply_email)
