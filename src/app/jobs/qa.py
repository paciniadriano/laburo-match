"""Answer one question about one job from its own text, with quotes code has found in it; or
the same question about many jobs at once (`ask_jobs`), one call per job.

Every question goes to the `job_qa` task. Routing some of them to extracted fields by keywords
would need a phrase table in every language, and a question routed wrongly gets a confident
wrong answer; one call per question a user asks costs little. The posting text never reaches
the host's context: it stays inside this bounded task, as untrusted data.

What the source declares in its own form fields (the work modality, where candidates may live,
the office, the pay, how the person is hired, and the lines its adapter writes: perks, what the
company says of itself) is not in the posting text, so it goes in as a block of its own: without
it, "can I work from Uruguay?" on a fully remote job whose text is silent would come back as
"not mentioned". A quote from that block is shown as the source's, never as the posting's.
"""

import logging
from typing import cast

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from src import llm
from src.app.jobs.extraction import posting_text
from src.app.jobs.verify import quote_in
from src.config.data.seniority import LEVEL_WORDS
from src.core.progress import Progress, no_progress
from src.db.models import Job
from src.db.session import release_connection
from src.llm.tasks import JOB_QA
from src.models.posting_qa import PostingAnswer
from src.models.profile import Seniority
from src.sources.registry import source_label

logger = logging.getLogger(__name__)

MAX_QUOTES = 3
_MODALITY_WORDS = {"remote": "remote", "hybrid": "hybrid", "onsite": "on-site"}
_EMPLOYMENT_WORDS = {
    "full_time": "full time",
    "part_time": "part time",
    "freelance": "freelance",
    "internship": "internship",
}


def board_lines(job: Job) -> list[str]:
    """The source's own fields, as lines the model may quote; none when it declares nothing.

    Where to work from is read only under a declared modality; the pay stands on its own
    (Google Jobs states it for postings whose modality it does not know)."""
    lines: list[str] = []
    if job.modality in _MODALITY_WORDS:
        lines.append(f"Work modality: {_MODALITY_WORDS[job.modality]}")
        if job.residence_text:
            where = "any country" if job.residence_text == "anywhere" else job.residence_text
            lines.append(f"Candidates may live in: {where}")
        if job.office_text:
            lines.append(f"Office: {job.office_text}")
    if job.salary_text:
        lines.append(f"Salary: {job.salary_text}")
    if job.employment_type in _EMPLOYMENT_WORDS:
        lines.append(f"Employment type: {_EMPLOYMENT_WORDS[job.employment_type]}")
    if level := LEVEL_WORDS.get(cast(Seniority, job.declared_seniority)):
        lines.append(f"Seniority: {level}")
    # A job built in memory has no column defaults until it is stored.
    lines += [line for line in (job.declared_text or "").splitlines() if line.strip()]
    return lines


def qa_input(job: Job, question: str) -> str:
    """The posting first and the question last: questions about the same job share a prefix
    the provider can cache."""
    parts = [posting_text(job)]
    lines = board_lines(job)
    if lines:
        parts.append(f"[As listed on {source_label(job.source)}]\n" + "\n".join(lines))
    parts.append(f"[Question]\n{question}")
    return "\n\n".join(parts)


def verify_answer(proposed: PostingAnswer, job: Job) -> PostingAnswer:
    """Keep the quotes found in the job's text or its source's block, then make the status
    agree with them: an answer with no quote left cannot be trusted, and a contradiction needs
    two statements."""
    text = posting_text(job)
    label = source_label(job.source)
    lines = board_lines(job)
    quotes: list[str] = []
    for quote in proposed.quotes[:MAX_QUOTES]:
        if quote_in(quote, text):
            kept = quote.strip()
        else:
            line = next((line for line in lines if quote_in(quote, line)), None)
            if line is None:
                continue
            kept = f"As listed on {label}: {line}"
        if kept not in quotes:
            quotes.append(kept)

    status = proposed.status
    if status == "not_mentioned" or not quotes:
        return PostingAnswer(status="not_mentioned", answer="", quotes=[])
    if status == "contradictory" and len(quotes) < 2:
        status = "ambiguous"
    return PostingAnswer(status=status, answer=proposed.answer.strip(), quotes=quotes)


async def answer_question(session: AsyncSession, job: Job, question: str) -> PostingAnswer:
    """No connection is held while the model answers: the job is already read."""
    await release_connection(session)
    return await answer_from_posting(job, question)


async def answer_from_posting(job: Job, question: str) -> PostingAnswer:
    """The model's answer from the job's text, kept only as far as code can verify it."""
    result = await llm.run(JOB_QA.name, qa_input(job, question))
    assert isinstance(result.output, PostingAnswer)
    return verify_answer(result.output, job)


async def answer_many(
    jobs: list[Job],
    question: str,
    workers: int,
    deadline: float,
    progress: Progress = no_progress,
) -> list[PostingAnswer | None]:
    """The same question to every job, in parallel; None for a job left unchecked.

    At most `workers` model calls at once. No call starts after `deadline` (anyio's clock),
    so the whole call ends in time for the host; one that started is never cut, since it is
    already paid for. A job whose call fails is left unchecked rather than failing the others.
    """
    answers: list[PostingAnswer | None] = [None] * len(jobs)
    limiter = anyio.Semaphore(workers)
    done = [0]

    async def ask(index: int, job: Job) -> None:
        async with limiter:
            if anyio.current_time() >= deadline:
                return
            try:
                answers[index] = await answer_from_posting(job, question)
            except Exception as error:
                # The type only: a provider's message could carry the posting's text.
                logger.warning("job_qa failed for one job of ask_jobs: %s", type(error).__name__)
                return
            done[0] += 1
            await progress(f"Checked {done[0]} of {len(jobs)} jobs…", done[0], len(jobs))

    async with anyio.create_task_group() as group:
        for index, job in enumerate(jobs):
            group.start_soon(ask, index, job)
    return answers
