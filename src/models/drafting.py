"""Contracts of the draft workflow's LLM tasks: the draft, sentence by sentence.

A draft is structured so code can check every sentence against the evidence it cites and, when
one cannot be supported, delete that sentence alone. A sentence that cites nothing is a
greeting, the opening or a close: code checks that it says nothing about the candidate.
"""

from typing import Literal

from pydantic import BaseModel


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
    """What the model may suggest: a CV line reworded so it shows what the job values. Additions
    are never the model's: code lists them from what the user told and from the posting's terms
    the CV never writes (`app/profile/cv_review.py`)."""

    kind: Literal["reword"]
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


# --- what `draft_application` returns: the draft as the user reads it, no evidence labels -----


class DraftAnswerOut(BaseModel):
    question: str
    answer: str


class CvSuggestionOut(BaseModel):
    # add: what the user told, which the CV never says; term: the posting's word for something
    # the user meets, which the CV never writes; reword: a CV line rewritten.
    kind: Literal["add", "term", "reword"]
    cv_line: str  # the CV line it changes, as written; "" for an addition or a term
    # The new text; for an addition, what to add, which the user writes from their own words
    # in `told`; for a term, the word to write.
    proposed: str
    reason: str  # the job requirement it answers
    told: str = ""  # for an addition: what the user said about it
    shown_by: list[str] = []  # for a term: the CV items that show it without naming it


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
