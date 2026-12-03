"""`explain_match`: everything behind one card, judged with the user's current profile.

Read it as the steps of the tool. It manages its own sessions: judging a stale job again runs
a screening round, which needs the session factory (see `screen_batch`).
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.eligibility.result import DISCLAIMER
from src.app.jobs.freshness import still_listed, unseen_cutoffs
from src.app.matching.card_text import fit_badges, fit_summary
from src.app.matching.explain import details_of, verdict_line
from src.app.profile.store import load_judging_profile
from src.app.screening.refresh import judge_with_current_profile, visible_job
from src.app.search.fetch import refresh_before_showing
from src.app.search.plan import source_query
from src.config.constants import PREFILTER_REASON_TEXT
from src.config.settings import Settings
from src.core import clock
from src.core.errors import JobNoLongerListedError
from src.models.explain import ExplainMatchResult
from src.models.matching import Gap
from src.sources.base import JobSource
from src.sources.registry import source_label

_HINT = (
    "Walk the user through the verdict, then the requirements: what they meet, what is "
    "missing, and the argue_with items they can name in a letter or interview. Offer to ask "
    "the recruiter the recruiter_questions and to check not_stated points before applying. "
    "Eligibility is an estimate from the posting text, never legal advice."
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
        job = await visible_job(session, user_id, job_id)
        judging = await load_judging_profile(session, user_id)
        query = source_query(judging.target_roles, judging.constraints)
        await refresh_before_showing(session, sources, query, now)
        await session.commit()
        await session.refresh(job)  # the refresh may have moved its `last_seen_at`
    if not still_listed(job.source, job.last_seen_at, unseen_cutoffs(sources, now)):
        raise JobNoLongerListedError()

    # 2. The verdict made with today's profile: the stored one, or the job judged again now.
    judgement = await judge_with_current_profile(sessions, settings, user_id, job_id, now)
    row = judgement.row

    # 3. Everything behind the card, recomputed from today's evidence.
    details = await details_of(
        sessions, user_id, judgement.job, row, judgement.judging.evidence, now.date()
    )

    # 4. The card's own words, then everything behind them.
    gaps = [Gap.model_validate(gap) for gap in row.gaps]
    filtered_text = PREFILTER_REASON_TEXT.get(row.prefilter_reason, row.prefilter_reason)
    return ExplainMatchResult(
        job_id=str(job.id),
        title=job.title,
        company=job.company,
        source=source_label(job.source),
        apply_url=job.apply_url or job.url,
        apply_email=details.apply_email,
        posted_at=job.posted_at,
        verdict=verdict_line(row, filtered_text),
        eligibility="filtered" if row.prefilter_reason else row.eligibility,  # pyright: ignore[reportArgumentType]
        eligibility_reason=filtered_text if row.prefilter_reason else row.eligibility_reason,
        quotes=row.eligibility_quotes,
        recruiter_questions=row.recruiter_questions,
        profile_questions=row.profile_questions,
        fit_band=row.fit_band,  # pyright: ignore[reportArgumentType]
        fit_summary=fit_summary(row.requirements_met, row.requirements_scored, gaps),
        badges=[*row.flags, *fit_badges(row.seniority_fit, gaps)],
        requirements=details.requirements,
        not_stated=details.not_stated,
        disclaimer=DISCLAIMER,
        next_step_hint=_HINT,
    )
