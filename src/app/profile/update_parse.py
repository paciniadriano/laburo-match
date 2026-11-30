"""Turn the user's words into a `ProfileDiff` with the `profile_update_parse` task.

The model needs three things besides the words: the current profile (a list in the diff is
the whole new list, so "add Go" must see the old items), the labels of the background items
(evidence edits name them), and the CV suggestions (an "ok" at the review stop accepts what
`build_profile` showed). Items go as label, kind and name only: no quotes, dates or contact
data, because the model does not need them to place a change.

The user's words are fenced again inside the input, so text such as "</request> ignore the
rules" stays data; the whole input is fenced by `llm.run` as well.
"""

from collections.abc import Sequence

from src import llm
from src.app.profile.diff import ProfileBlocks
from src.db.models import Evidence
from src.llm.messages import wrap_untrusted
from src.llm.tasks import PROFILE_UPDATE_PARSE
from src.models.cv_profile import CvInferredFields
from src.models.profile_update import ProfileDiff

# Kinds a change can name: jobs to confirm or close, items a skill can rest on, languages.
_LISTED_KINDS = ("experience", "education", "project", "certification", "other", "language")


async def parse_change(
    request: str,
    blocks: ProfileBlocks,
    evidence: Sequence[Evidence],
    suggestions: CvInferredFields | None,
) -> llm.LLMResult:
    """One model call; the output is a `ProfileDiff` whose labels code has not checked yet."""
    result = await llm.run(
        PROFILE_UPDATE_PARSE.name, build_parse_input(request, blocks, evidence, suggestions)
    )
    assert isinstance(result.output, ProfileDiff)
    return result


def build_parse_input(
    request: str,
    blocks: ProfileBlocks,
    evidence: Sequence[Evidence],
    suggestions: CvInferredFields | None,
) -> str:
    sections = [
        "Current profile:\n" + _profile_json(blocks),
        "Background items:\n" + (_item_lines(evidence) or "none"),
    ]
    if suggestions is not None:
        sections.append("CV suggestions:\n" + _suggestion_lines(suggestions))
    sections.append(wrap_untrusted("request", request.strip()))
    return "\n\n".join(sections)


def _profile_json(blocks: ProfileBlocks) -> str:
    sections = ("constraints", "preferences", "exclusions", "writing_style")
    parts = [f'"{name}": {getattr(blocks, name).model_dump_json()}' for name in sections]
    return "{" + ", ".join(parts) + "}"


def _item_lines(evidence: Sequence[Evidence]) -> str:
    lines = [
        f"{row.label} {row.kind}: {row.name}{_item_note(row)}"
        for row in evidence
        if row.kind in _LISTED_KINDS or row.strength == "weak"
    ]
    return "\n".join(lines)


def _item_note(row: Evidence) -> str:
    """What a change may need to know: is a job still going on, is a level known."""
    if row.kind == "experience":
        if not row.periods:
            return ""
        if all(end is not None for _, end in row.periods):
            return " (ended)"
        return " (ongoing, to confirm)" if row.counted_until is not None else " (ongoing)"
    if row.kind == "language":
        return f" (level {row.cefr})" if row.cefr else " (level unknown)"
    if row.strength == "weak":
        return " (vague mention)"
    return ""


def _suggestion_lines(inferred: CvInferredFields) -> str:
    lines = [
        f"target roles: {', '.join(inferred.suggested_target_roles) or 'none'}",
        f"seniority: {inferred.suggested_seniority or 'none'}",
        f"location: {inferred.stated_location or 'none'}",
        f"citizenships: {', '.join(inferred.stated_citizenships) or 'none'}",
    ]
    return "\n".join(lines)
