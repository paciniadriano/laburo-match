"""`job_qa` output contract and the `ask_posting` tool result."""

from typing import Literal

from pydantic import BaseModel

# answered: the posting says it. not_mentioned: it does not. ambiguous: what it says leaves the
# answer unclear. contradictory: two of its statements disagree.
AnswerStatus = Literal["answered", "not_mentioned", "ambiguous", "contradictory"]


class PostingAnswer(BaseModel):
    """What the model proposes; code keeps only the quotes it finds in the job's text."""

    status: AnswerStatus
    answer: str  # in English, one or two sentences; "" when not mentioned
    quotes: list[str]  # verbatim from the job's text, in its own language


class AskPostingResult(BaseModel):
    job_id: str
    status: AnswerStatus
    answer: str  # in English: the host says it in the user's language
    # Verbatim from the posting, or "As listed on <source>: ..." for what the source declares.
    quotes: list[str]
    next_step_hint: str


# The list a job is in for the user: `ask_jobs` asks every list but the filtered one.
JobList = Literal["to_review", "saved", "applied", "archived"]


class JobAnswer(BaseModel):
    job_id: str
    title: str
    company: str
    in_list: JobList
    status: AnswerStatus  # answered or contradictory: the others are only counted
    answer: str  # in English: the host says it in the user's language
    quotes: list[str]  # verbatim from the posting, or "As listed on <source>: ..."


class AskJobsResult(BaseModel):
    asked: int  # jobs the question was asked about
    answers: list[JobAnswer]  # the jobs whose posting answers it, in list order
    answers_total: int  # all of them, when more than `answers` holds
    not_answered: int  # not mentioned, or mentioned without a clear answer (ambiguous)
    # Those postings' companies, for what the host itself may know of them.
    not_answered_companies: list[str]
    unchecked_job_ids: list[str]  # not asked in time, or the model failed on them
    next_step_hint: str
