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
