"""A stored draft as the user reads it: plain text, without the evidence labels code checks."""

from typing import Any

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
        letter="\n\n".join(_text(p.sentences) for p in content.letter),
        answers=[
            DraftAnswerOut(question=a.question, answer=_text(a.sentences)) for a in content.answers
        ],
        cv_suggestions=[
            CvSuggestionOut(
                kind=s.kind,
                cv_line=s.cv_quote,
                # A highlight moves the line first as it is: a rewrite the model adds anyway
                # ("; ran" becoming "and ran") would only look like a change to make.
                proposed="" if s.kind == "highlight" else s.proposed,
                reason=s.reason,
            )
            for s in content.cv_suggestions
        ],
        summary=content.summary,
        checklist=stored.get("checklist", []),
        next_step_hint=hint,
    )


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
