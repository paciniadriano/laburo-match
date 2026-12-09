"""The last step of a draft: what still fails a truthfulness rule after the last edit is deleted.

The edit loop is capped, so a model that keeps writing an unsupported sentence must not decide
what the user reads: code deletes that sentence alone, or the whole CV suggestion, and keeps the
rest. Form failures (length, language) never delete anything; they stay with the draft for the
eval. Deleting never creates a new failure (it can only lower the count of job sentences), so
the net needs no second check.

An answer left with no sentence becomes a placeholder: the posting asks the question, so the
user still has to answer it.
"""

from dataclasses import dataclass
from typing import Literal

from src.app.drafting.checks import LABELS, CheckFailure, Place
from src.config.constants import MAX_CV_SUGGESTIONS
from src.models.drafting import Answer, CvSuggestion, DraftContent, Paragraph, Sentence


@dataclass(frozen=True)
class NetResult:
    draft: DraftContent
    # The truthfulness failures whose sentence or suggestion was deleted: what the eval counts.
    removed: list[CheckFailure]


def apply_safety_net(draft: DraftContent, failures: list[CheckFailure]) -> NetResult:
    removed = [failure for failure in failures if failure.truthfulness]
    doomed = {failure.place for failure in removed}
    letter = [
        Paragraph(sentences=kept)
        for p, paragraph in enumerate(draft.letter, 1)
        if (kept := _kept(paragraph.sentences, "letter", p, doomed))
    ]
    answers = [
        Answer(
            question=answer.question,
            sentences=_kept(answer.sentences, "answer", a, doomed)
            or [Sentence(text=f"[To fill in: {answer.question}]", evidence_ids=[], gap="")],
        )
        for a, answer in enumerate(draft.answers, 1)
    ]
    suggestions = [
        _without_labels(suggestion)
        for s, suggestion in enumerate(draft.cv_suggestions, 1)
        if Place("suggestion", s) not in doomed
    ][:MAX_CV_SUGGESTIONS]
    clean = DraftContent(
        letter=letter, answers=answers, cv_suggestions=suggestions, summary=draft.summary
    )
    return NetResult(draft=clean, removed=removed)


def _kept(
    sentences: list[Sentence], part: Literal["letter", "answer"], index: int, doomed: set[Place]
) -> list[Sentence]:
    return [
        sentence.model_copy(update={"text": _strip_labels(sentence.text)})
        for s, sentence in enumerate(sentences, 1)
        if Place(part, index, s) not in doomed
    ]


def _without_labels(suggestion: CvSuggestion) -> CvSuggestion:
    return suggestion.model_copy(update={"proposed": _strip_labels(suggestion.proposed)})


def _strip_labels(text: str) -> str:
    return LABELS.sub("", text).strip()
