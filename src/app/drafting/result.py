"""A stored draft as the user reads it: plain text, without the evidence labels code checks.

Its CV suggestions start with the additions code found (what the user told that this job asks
for, in their words, then the posting's words for what they meet that the CV never writes),
then the model's rewords, at most MAX_CV_SUGGESTIONS.
"""

from typing import Any

from src.app.drafting.inputs import DraftContext
from src.app.matching.split import atom_key
from src.app.profile.cv_review import told_additions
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
        letter="\n\n".join(_text(p.sentences) for p in content.letter),
        answers=[
            DraftAnswerOut(question=a.question, answer=_text(a.sentences)) for a in content.answers
        ],
        cv_suggestions=[*_additions(stored), *_model_suggestions(content)][:MAX_CV_SUGGESTIONS],
        summary=content.summary,
        checklist=stored.get("checklist", []),
        next_step_hint=hint,
    )


def additions_of(context: DraftContext) -> list[dict[str, Any]]:
    """What the user told that this job asks for, then the names the CV shows but never
    writes, kept with the draft as JSON. A name the user told about is already the first kind."""
    keys = {atom_key(atom) for atom in context.atoms}
    told = told_additions(keys, context.evidence.values(), context.cv_text)
    told_keys = {atom_key(item.name) for item in told}
    return [
        *({"kind": "add", "name": item.name, "told": item.words} for item in told),
        *(
            {"kind": "term", "name": part.term, "told": "", "shown_by": list(part.shown_by)}
            for part in context.unwritten
            if atom_key(part.term) not in told_keys
        ),
    ]


def _additions(stored: dict[str, Any]) -> list[CvSuggestionOut]:
    return [
        CvSuggestionOut(
            kind="term" if addition.get("kind") == "term" else "add",
            cv_line="",
            proposed=addition["name"],
            reason="This job asks for it",
            told=addition["told"],
            shown_by=addition.get("shown_by", []),
        )
        for addition in stored.get("additions", [])
    ]


def _model_suggestions(content: DraftContent) -> list[CvSuggestionOut]:
    return [
        CvSuggestionOut(
            kind="reword",
            cv_line=shown_line(s.cv_quote),
            proposed=s.proposed,
            reason=s.reason,
        )
        for s in content.cv_suggestions
    ]


def shown_line(cv_quote: str) -> str:
    """The CV line as a person reads it: the quote is copied from the PDF's text, which keeps
    its bullet and the line breaks of the page ("- Led the migration… initial load\n  time")."""
    return " ".join(cv_quote.split()).lstrip("-•*· ").strip()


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
