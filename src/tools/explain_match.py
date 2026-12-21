"""`explain_match`: everything behind one card, judged with the user's current profile.

Read it as the steps of the tool. It manages its own sessions: judging a stale job again runs
a screening round, which needs the session factory (see `screen_batch`).
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.jobs.showing import job_to_show
from src.app.matching.explain import details_of, explanation
from src.app.profile.store import load_judging_profile
from src.app.screening.refresh import judge_with_current_profile
from src.app.search.plan import source_query
from src.config.settings import Settings
from src.core import clock
from src.models.explain import ExplainMatchResult
from src.prompts import next_steps
from src.sources.base import JobSource

_HINT = (
    "Walk the user through the verdict, then the requirements: what they meet, what is "
    "missing, and the argue_with items they can name in a letter or interview. Offer to ask "
    "the recruiter the recruiter_questions and to check not_stated points before applying. "
    "Eligibility is an estimate from the posting text, never legal advice. When parts are "
    f"missing or partly met, end with one line, unasked: {next_steps.FIT_FROM_CV}. If the user "
    "says the fit is wrong, ask which of the missing or partly met parts they do have and where."
)


async def explain_match_tool(
    sessions: async_sessionmaker[AsyncSession],
    sources: list[JobSource],
    settings: Settings,
    user_id: UUID,
    job_id: str,
) -> ExplainMatchResult:
    now = clock.now()

    # 1. Its source must still list it (Get on Board's terms), checked before paying to judge
    #    it again. The refresh asks nothing when a search did it recently.
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
        query = source_query(judging.target_roles, judging.constraints)
        await job_to_show(session, sources, query, user_id, job_id, now)
        await session.commit()

    # 2. The verdict made with today's profile: the stored one, or the job judged again now.
    judgement = await judge_with_current_profile(sessions, settings, user_id, job_id, now)
    row = judgement.row

    # 3. Everything behind the card, recomputed from today's evidence.
    details = await details_of(
        sessions, user_id, judgement.job, row, judgement.judging.evidence, now.date()
    )
    return explanation(row, judgement.job, details, _HINT)
