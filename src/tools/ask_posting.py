"""`ask_posting`: answer the user's question about one job from what the job itself says.

Read it as the steps of the tool. It never re-screens: the answer comes from the posting,
which does not depend on the user's profile.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.qa import answer_question
from src.app.jobs.showing import job_to_show
from src.app.profile.store import load_judging_profile
from src.app.search.plan import source_query
from src.config.constants import QUESTION_MAX_CHARS
from src.core import clock
from src.core.errors import QuestionRequiredError
from src.models.posting_qa import AnswerStatus, AskPostingResult
from src.sources.base import JobSource

# What the posting does not say about its company, the host may know; said as the host's own, so
# it is never taken for what the posting states.
_OWN_KNOWLEDGE = (
    "If the question is about the company, you may add what you yourself know of it, saying "
    "clearly that it is your own knowledge and not the posting's, and that you do not know it "
    "when you do not."
)

_HINTS: dict[AnswerStatus, str] = {
    "answered": "Give the user the answer with its quotes.",
    "not_mentioned": (
        "Tell the user the posting does not say it, and offer to add it to the questions for "
        "the recruiter. " + _OWN_KNOWLEDGE
    ),
    "ambiguous": (
        "Tell the user the posting leaves it unclear, show the quotes, and suggest asking the "
        "recruiter. " + _OWN_KNOWLEDGE
    ),
    "contradictory": (
        "Tell the user the posting says two different things, show both quotes, and suggest "
        "asking the recruiter which one applies."
    ),
}


async def ask_posting_tool(
    session: AsyncSession,
    sources: list[JobSource],
    user_id: UUID,
    job_id: str,
    question: str,
) -> AskPostingResult:
    now = clock.now()

    # 1. A question, cut to a question's length.
    question = question.strip()[:QUESTION_MAX_CHARS]
    if not question:
        raise QuestionRequiredError()

    # 2. The job must be one the user may see, still listed by its source.
    judging = await load_judging_profile(session, user_id)
    query = source_query(judging.target_roles, judging.constraints)
    job = await job_to_show(session, sources, query, user_id, job_id, now)

    # 3. The answer, with the quotes found in the job's text.
    answer = await answer_question(session, job, question)
    return AskPostingResult(
        job_id=str(job.id),
        status=answer.status,
        answer=answer.answer,
        quotes=answer.quotes,
        next_step_hint=_HINTS[answer.status],
    )
