"""Check every evidence label in a `ProfileDiff` against the user's active evidence.

The model only sees active labels, so a wrong one is its mistake or an injected instruction
("confirm E2"), never something to apply. A wrong part is taken out of the diff and reported
with its reason, and the rest of the answer still goes to the preview: the user answered every
review question in one message and should not have to repeat the parts that were fine.

A skill or project the user adds that rests on a job, study or project of theirs is `detailed`
(shown in use) unless they rate it basic: the common-gaps question asks where they used it, and
"I used Python at Publicis" answers it. Its years still come only from jobs linked to the
requirement, never from `based_on`.

Pure function: the caller passes the active rows, so the rules are testable without a database.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from src.db.models import Evidence
from src.models.profile_update import LanguageLevelEdit, ProfileDiff, UserEvidenceItem

# What a skill or project the user adds may rest on: where they could have used it.
_SUPPORT_KINDS = frozenset({"experience", "education", "project", "certification", "other"})


@dataclass(frozen=True)
class LabelCheck:
    diff: ProfileDiff  # only parts whose labels name the right active items
    not_applied: list[str]  # one line per part taken out, with the reason


def check_labels(diff: ProfileDiff, active: Sequence[Evidence]) -> LabelCheck:
    by_label = {row.label: row for row in active}
    rejected: list[str] = []

    language_levels = [
        edit
        for edit in (
            _language_edit(edit, active, by_label, rejected) for edit in diff.language_levels
        )
        if edit is not None
    ]

    ongoing_confirmed = []
    for label in diff.ongoing_confirmed:
        if _is_ongoing_job(by_label.get(label)):
            ongoing_confirmed.append(label)
        else:
            rejected.append(
                f"Still working at {_named(label, by_label)}: it is not an ongoing job of yours."
            )

    jobs_ended = []
    for ended in diff.jobs_ended:
        if _is_ongoing_job(by_label.get(ended.label)):
            jobs_ended.append(ended)
        else:
            rejected.append(
                f"{_named(ended.label, by_label)} ended: it is not an ongoing job of yours."
            )

    education_status = []
    for edit in diff.education_status:
        row = by_label.get(edit.label)
        if row is not None and row.kind == "education":
            education_status.append(edit)
        else:
            rejected.append(
                f"{_named(edit.label, by_label)} {edit.status.replace('_', ' ')}: it is not one "
                "of your studies."
            )

    evidence_added = []
    for item in diff.evidence_added:
        wrong = [label for label in item.based_on if not _can_support(by_label.get(label))]
        if wrong:
            rejected.append(
                f"{item.name}: {', '.join(_named(label, by_label) for label in wrong)} is not "
                "a job, study or project of yours."
            )
        else:
            evidence_added.append(_shown_in_use(item))

    cleaned = diff.model_copy(
        update={
            "language_levels": language_levels,
            "ongoing_confirmed": ongoing_confirmed,
            "jobs_ended": jobs_ended,
            "education_status": education_status,
            "evidence_added": evidence_added,
        }
    )
    return LabelCheck(diff=cleaned, not_applied=rejected)


def _shown_in_use(item: UserEvidenceItem) -> UserEvidenceItem:
    """Where they used it makes it detailed; a level they call basic stays weak."""
    if item.based_on and item.strength == "mention":
        return item.model_copy(update={"strength": "detailed"})
    return item


def _language_edit(
    edit: LanguageLevelEdit,
    active: Sequence[Evidence],
    by_label: dict[str, Evidence],
    rejected: list[str],
) -> LanguageLevelEdit | None:
    """The edit, pointed at the right item, or None when it names something else.

    "" is a language the CV does not list; if it does list it after all, the existing item
    gets the level, so a language never has two items.
    """
    if edit.label == "":
        existing = next(
            (row for row in active if row.kind == "language" and row.language == edit.language),
            None,
        )
        return edit if existing is None else edit.model_copy(update={"label": existing.label})
    row = by_label.get(edit.label)
    if row is None or row.kind != "language":
        rejected.append(
            f"Level {edit.cefr}: {_named(edit.label, by_label)} is not one of your languages."
        )
        return None
    if row.language != edit.language:
        rejected.append(f"Level {edit.cefr}: {row.name} is not {edit.name or edit.language}.")
        return None
    return edit


def _named(label: str, by_label: Mapping[str, Evidence]) -> str:
    """The item as the user knows it: these lines are shown as they are, and the user never
    sees labels. A label not in the active profile names something already replaced."""
    row = by_label.get(label)
    return row.name if row is not None else "an item no longer in your profile"


def _is_ongoing_job(row: Evidence | None) -> bool:
    return (
        row is not None and row.kind == "experience" and any(end is None for _, end in row.periods)
    )


def _can_support(row: Evidence | None) -> bool:
    return row is not None and row.kind in _SUPPORT_KINDS
