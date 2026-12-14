"""Contracts of the draft workflow's LLM tasks: the draft, sentence by sentence.

A draft is structured so code can check every sentence against the evidence it cites and, when
one cannot be supported, delete that sentence alone. A sentence that cites nothing is the
opening or a close: code checks that it says nothing about the candidate. The greeting, the
sign-off and the signature are their own fields, so code lays the letter out (the greeting on
its own line, the name under the sign-off) whatever the model does with paragraphs.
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


class DraftContent(BaseModel):
    """What `draft_write` and `draft_edit` return."""

    greeting: str  # "Hello Acme team,"
    letter: list[Paragraph]  # the body, in the posting's language: opening, ideas, close
    sign_off: str  # "Best regards,"
    signature: str  # the name the letter is signed with
    answers: list[Answer]  # only for questions the posting asks
    summary: list[str]  # in English: what the draft emphasizes, at most 3 lines


# --- what `draft_application` returns: the draft as the user reads it, no evidence labels -----


class DraftAnswerOut(BaseModel):
    question: str
    answer: str


class CvSuggestionOut(BaseModel):
    # add: what the user told that this job asks for and the CV does not show, grouped by the
    # CV's job, study or project where they used it; term: the posting's name for something the
    # CV shows but never writes. Code builds both; the model never suggests a CV change.
    kind: Literal["add", "term"]
    items: list[str]  # add: what to write, in the user's own words; term: the word to write
    place: str = ""  # add: the CV's job, study or project to write it in; "" when none
    told: list[str] = []  # add: the user's words, one per item
    shown_by: list[str] = []  # term: the CV items that show it without naming it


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
    # Its source stopped listing the job: only the title and the letter as the user sent it.
    no_longer_listed: bool = False
    next_step_hint: str
