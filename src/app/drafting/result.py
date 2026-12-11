"""A stored draft as the user reads it: plain text, without the evidence labels code checks.

Its CV suggestions are code's alone, never the model's: what the user told that this job asks
for, in their words, then the posting's names for parts the CV shows but never writes, at most
MAX_CV_SUGGESTIONS.
"""

from typing import Any

from src.app.drafting.inputs import DraftContext
from src.app.matching.split import atom_key
from src.app.profile.cv_review import by_place, told_additions
from src.config.constants import MAX_CV_SUGGESTIONS
from src.db.models import Job
from src.models.drafting import (
    CvSuggestionOut,
    DraftAnswerOut,
    DraftApplicationResult,
    DraftContent,
    Sentence,
)


def draft_result(job: Job, stored: dict[str, Any], hint: str) -> DraftApplicationResult:
    """`stored` is the workflow's output as the `drafts` row keeps it."""
    content = DraftContent.model_validate(stored["content"])
    return DraftApplicationResult(
        job_id=str(job.id),
        title=job.title,
        company=job.company or "",
        status="done",
        letter=letter_text(content),
        answers=[
            DraftAnswerOut(question=a.question, answer=_text(a.sentences)) for a in content.answers
        ],
        cv_suggestions=_additions(stored)[:MAX_CV_SUGGESTIONS],
        summary=content.summary,
        checklist=stored.get("checklist", []),
        next_step_hint=hint,
    )


def letter_text(content: DraftContent) -> str:
    """The letter as the user reads it: the greeting on its own, the body's paragraphs, then
    the sign-off with the name on the line under it."""
    body = [_text(paragraph.sentences) for paragraph in content.letter]
    closing = "\n".join(part for part in (content.sign_off, content.signature) if part.strip())
    return "\n\n".join(part.strip() for part in (content.greeting, *body, closing) if part.strip())


def additions_of(context: DraftContext) -> list[dict[str, Any]]:
    """What the user told that this job asks for, by the CV's place where they used it, then
    the names the CV shows but never writes, kept with the draft as JSON."""
    keys = {atom_key(atom) for atom in context.atoms}
    told = told_additions(keys, context.evidence.values(), context.cv_text)
    groups = by_place((item, None) for item in told)
    suggestions = [
        CvSuggestionOut(
            kind="add",
            place=place,
            items=[item.name for item, _ in group],
            told=[item.words for item, _ in group],
        )
        for place, group in groups.items()
    ] + [
        CvSuggestionOut(kind="term", items=[part.term], shown_by=list(part.shown_by))
        for part in context.unwritten
    ]
    return [suggestion.model_dump(mode="json") for suggestion in suggestions]


def _additions(stored: dict[str, Any]) -> list[CvSuggestionOut]:
    return [CvSuggestionOut.model_validate(addition) for addition in stored.get("additions", [])]


def in_progress_result(job: Job, hint: str) -> DraftApplicationResult:
    return DraftApplicationResult(
        job_id=str(job.id),
        title=job.title,
        company=job.company or "",
        status="in_progress",
        next_step_hint=hint,
    )


def _text(sentences: list[Sentence]) -> str:
    return " ".join(sentence.text for sentence in sentences)
