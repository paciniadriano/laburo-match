"""`ask_jobs`: one question over every job of the user ("which ones have a social impact?").

Read it as the steps of the tool. Every job but the filtered ones is asked (the list to review,
then saved, applied and archived: archiving only takes a job out of the way), through the same
`job_qa` call `ask_posting` makes, one job per call, many at once. The postings never reach
the host: it gets the jobs whose posting answers the question (or contradicts itself on it),
with verified quotes, and only a count of the rest. An unclear answer ("competitive salary"
for "do they pay in dollars?") counts with the silent ones: a question over every job filters
them, and a list of maybes buries the jobs that say it. A question no posting answers ("is
the company nonprofit?") is common, so the host gets those companies' names, to add what it
knows of them as its own knowledge, never as the postings'.

The clock starts with the call: refreshing the sources counts against the same budget, so the
whole call ends in time for the host even after a cold start.
"""

from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.freshness import unseen_cutoffs
from src.app.jobs.qa import answer_many
from src.app.profile.store import load_judging_profile
from src.app.screening.listing import decided_jobs, judged_jobs
from src.app.screening.screening_hash import screening_hash
from src.app.search.fetch import refresh_before_showing
from src.app.search.plan import source_query
from src.config.constants import ASK_JOBS_MAX_ANSWERS, ASK_JOBS_MAX_COMPANIES, QUESTION_MAX_CHARS
from src.config.settings import Settings
from src.core import clock
from src.core.errors import JobNotFoundError, QuestionRequiredError
from src.core.progress import Progress, no_progress
from src.db.models import Job
from src.db.session import release_connection
from src.models.posting_qa import AskJobsResult, JobAnswer, JobList, PostingAnswer
from src.sources.base import JobSource


async def ask_jobs_tool(
    session: AsyncSession,
    sources: list[JobSource],
    settings: Settings,
    user_id: UUID,
    question: str,
    job_ids: list[str],
    progress: Progress = no_progress,
) -> AskJobsResult:
    # Real elapsed time on purpose: this is how long the user waits, not business time.
    deadline = anyio.current_time() + settings.screen_round_seconds
    now = clock.now()

    # 1. A question, cut to a question's length.
    question = question.strip()[:QUESTION_MAX_CHARS]
    if not question:
        raise QuestionRequiredError()

    # 2. Confirm with their source the jobs that must be confirmed to be shown.
    judging = await load_judging_profile(session, user_id)
    query = source_query(judging.target_roles, judging.constraints)
    await refresh_before_showing(session, sources, query, now)

    # 3. Every job of the user but the filtered ones, as their lists order them; or only the
    #    ones a follow-up question names.
    cutoffs = unseen_cutoffs(sources, now)
    to_review = await judged_jobs(
        session,
        user_id,
        "to_review",
        screening_hash(judging),
        now,
        judging.target_roles,
        cutoffs,
        judging.exclusions.max_job_age_days or settings.job_max_age_days,
    )
    jobs: list[tuple[Job, JobList]] = [(job, "to_review") for _, job in to_review.ordered]
    jobs += await decided_jobs(session, user_id, ("saved", "applied", "archived"), cutoffs)
    jobs = _only(jobs, job_ids)

    # 4. The question to each posting, with no connection held while the model answers.
    await release_connection(session)
    await progress(f"Asking {len(jobs)} postings…", 0, len(jobs))
    answers = await answer_many(
        [job for job, _ in jobs], question, settings.llm_concurrency, deadline, progress
    )

    # 5. The jobs whose posting answers it, and only a count of the rest.
    return _result(jobs, answers)


def _only(jobs: list[tuple[Job, JobList]], job_ids: list[str]) -> list[tuple[Job, JobList]]:
    """The jobs a follow-up names, in their lists' order; an id not among the user's jobs is
    named in the error (a filtered job, a closed one, or one that is not theirs)."""
    wanted = list(dict.fromkeys(job_id.strip() for job_id in job_ids if job_id.strip()))
    if not wanted:
        return jobs
    known = {str(job.id) for job, _ in jobs}
    for job_id in wanted:
        if job_id not in known:
            raise JobNotFoundError(job_id)
    return [(job, in_list) for job, in_list in jobs if str(job.id) in wanted]


def _result(jobs: list[tuple[Job, JobList]], answers: list[PostingAnswer | None]) -> AskJobsResult:
    said: list[JobAnswer] = []
    unanswered: list[str] = []
    unchecked: list[str] = []
    for (job, in_list), answer in zip(jobs, answers, strict=True):
        if answer is None:
            unchecked.append(str(job.id))
        elif answer.status in ("not_mentioned", "ambiguous"):
            unanswered.append(job.company)
        else:
            said.append(
                JobAnswer(
                    job_id=str(job.id),
                    title=job.title,
                    company=job.company,
                    in_list=in_list,
                    status=answer.status,
                    answer=answer.answer,
                    quotes=answer.quotes,
                )
            )
    companies = list(dict.fromkeys(company for company in unanswered if company))
    return AskJobsResult(
        asked=len(jobs),
        answers=said[:ASK_JOBS_MAX_ANSWERS],
        answers_total=len(said),
        not_answered=len(unanswered),
        not_answered_companies=companies[:ASK_JOBS_MAX_COMPANIES],
        unchecked_job_ids=unchecked,
        next_step_hint=_hint(len(said), len(unanswered), len(unchecked)),
    )


def _hint(said: int, unanswered: int, unchecked: int) -> str:
    hint = (
        "Tell the user which jobs' postings answer the question, numbered from 1, each with its "
        "answer in their language and its quote; name its list only when in_list is saved, "
        "applied or archived (to_review is the default: saying it reads as 'not seen yet'); a "
        "'contradictory' one is a doubt, not a yes: show both quotes. "
        if said
        else "Tell the user no posting answers it clearly. "
    )
    if said > ASK_JOBS_MAX_ANSWERS:
        hint += (
            f"Only the first {ASK_JOBS_MAX_ANSWERS} of {said} are here: say so, and suggest a "
            "narrower question. "
        )
    if unanswered:
        hint += (
            f"{unanswered} postings do not answer it clearly: say so. For their companies "
            "(not_answered_companies) you may add what you yourself know of them, saying "
            "clearly that it is your own knowledge and not the posting's, and that you do not "
            "know a company when you do not. "
        )
    if unchecked:
        hint += (
            f"{unchecked} jobs could not be checked in time: offer to ask again about them "
            "(ask_jobs with unchecked_job_ids as job_ids). "
        )
    return hint + (
        "If the question was asked in the positive for jobs that lack something, the answer "
        "is every job but the ones returned, and a posting that does not mention it is not a "
        "no. "
        "A question about some of these jobs only ('of those, which pay in dollars?'): "
        "ask_jobs with their job_ids. To save or archive some: record_decision with their "
        "job_ids."
    )
