"""Contracts of the draft workflow's LLM tasks: the draft, sentence by sentence, and its review.

A draft is structured so code can check every sentence against the evidence it cites and, when
one cannot be supported, delete that sentence alone. A sentence that cites nothing is a
greeting, a close or "why this job": code checks that it says nothing about the candidate.
"""

from typing import Literal

from pydantic import BaseModel

RubricRule = Literal[
    "specific_opening",
    "proofs_answer_key_requirements",
    "gap_argued_honestly",
    "no_claim_without_evidence",
    "answers_direct",
    "suggestions_specific_to_job",
]


class Sentence(BaseModel):
    text: str
    # Labels of the evidence items whose own words support the sentence; [] when it says
    # nothing about the candidate.
    evidence_ids: list[str]
    # The job requirement this sentence argues as a gap ("Kubernetes"), or "". Only a gap
    # sentence may name what the candidate lacks.
    gap: str


class Paragraph(BaseModel):
    sentences: list[Sentence]


class Answer(BaseModel):
    question: str  # copied from the posting
    sentences: list[Sentence]


class CvSuggestion(BaseModel):
    """What the model may suggest: a CV line to put first or to reword. Additions are never
    the model's: code lists them from what the user told (`app/profile/cv_review.py`)."""

    kind: Literal["highlight", "reword"]
    cv_quote: str  # the CV line, exactly as written
    proposed: str  # in the CV's language
    reason: str  # the job requirement it answers
    evidence_ids: list[str]


class DraftContent(BaseModel):
    """What `draft_write` and `draft_edit` return."""

    letter: list[Paragraph]  # in the posting's language
    answers: list[Answer]  # only for questions the posting asks
    cv_suggestions: list[CvSuggestion]
    summary: list[str]  # in English: what the draft emphasizes, at most 3 lines


class RubricFailure(BaseModel):
    rule: RubricRule
    where: str  # "letter paragraph 2", "answer 1", "suggestion 3"
    problem: str
    fix: str


class DraftReview(BaseModel):
    """What `draft_review` returns: only the checklist questions the draft fails."""

    failures: list[RubricFailure]


# --- what `draft_application` returns: the draft as the user reads it, no evidence labels -----


class DraftAnswerOut(BaseModel):
    question: str
    answer: str


class CvSuggestionOut(BaseModel):
    kind: Literal["add", "highlight", "reword"]
    cv_line: str  # the CV line it changes, as written; "" for an addition
    # The new text; "" for a highlight, which puts the line first as it is; for an addition,
    # what to add, which the user writes from their own words in `told`.
    proposed: str
    reason: str  # the job requirement it answers
    told: str = ""  # for an addition: what the user said about it


class DraftApplicationResult(BaseModel):
    job_id: str
    title: str
    company: str
    status: Literal["in_progress", "done"]
    letter: str = ""  # paragraphs separated by a blank line
    answers: list[DraftAnswerOut] = []
    cv_suggestions: list[CvSuggestionOut] = []
    summary: list[str] = []  # in English: what the draft emphasizes and which gap it argues
    checklist: list[str] = []  # what to do before sending it
    next_step_hint: str
