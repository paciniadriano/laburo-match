"""`analyze_posting`: judge a posting the user pasted, as privately as if it were their own.

Read it as the steps of the tool. The server never opens the link; the text is all it reads.
The answer is `explain_match`'s, since someone who pastes a posting asks exactly that: can I
apply, and how well do I fit?
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.jobs.pasted import checked_company, checked_text, checked_url, store_pasted_job
from src.app.matching.explain import details_of, explanation
from src.app.profile.store import load_judging_profile
from src.app.screening.refresh import judge_with_current_profile
from src.config.settings import Settings
from src.core import clock
from src.core.errors import NotAJobPostingError
from src.models.explain import ExplainMatchResult
from src.prompts import next_steps

_HINT = (
    "Tell the user whether they can apply and how well they fit, then the requirements they "
    "miss and the argue_with items they can name. The job is private to this user: pass its "
    "job_id to ask_posting or explain_match for more. Eligibility is an estimate from the "
    "posting text, never legal advice. When parts are missing or partly met, end with one "
    f"line, unasked: {next_steps.FIT_FROM_CV}."
)


async def analyze_posting_tool(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    user_id: UUID,
    text: str,
    url: str = "",
    company: str = "",
) -> ExplainMatchResult:
    now = clock.now()

    # 1. Clean text, a reference link (never opened) and the employer's name when the text
    #    writes it; a complete profile to judge with.
    cleaned, link = checked_text(text), checked_url(url)
    employer = checked_company(company, cleaned)
    async with sessions() as session:
        await load_judging_profile(session, user_id)  # PROFILE_REQUIRED before storing anything
        # 2. The user's private job for this text: the same text pasted again is the same job.
        job_id = await store_pasted_job(session, user_id, cleaned, link, now, employer)
        await session.commit()

    # 3. Judged like any other job, as a `single` run; the same text and profile again reuse
    #    the verdict without a call.
    judgement = await judge_with_current_profile(sessions, settings, user_id, str(job_id), now)
    details = await details_of(
        sessions, user_id, judgement.job, judgement.row, judgement.judging.evidence, now.date()
    )

    # 4. A text that is not a posting has nothing to explain.
    if not details.is_job_posting:
        raise NotAJobPostingError()
    return explanation(judgement.row, judgement.job, details, _HINT)
