"""The words a card shows about fit: one pro/con line and short badges.

Built in code from what screening stored (counts, gaps, seniority), so the card costs no LLM
call and says the same thing every time. The full requirements table is `explain_match`'s job;
the card only answers "how well, and what is the first thing missing?".
"""

from collections.abc import Sequence

from src.models.matching import Gap

SENIORITY_TEXT: dict[str, str] = {
    "under": "Asks for a higher seniority than yours",
    "over": "Asks for a lower seniority than yours",
    "fit": "Seniority matches yours",
}


# A matched job with nothing to score: in practice an aggregator's summary of a paragraph,
# whose whole posting is behind its link. Said, so the host never invents "not calculated yet".
NO_REQUIREMENTS = (
    "The posting lists no requirements to compare with your profile: open its link to read "
    "it whole, and paste it here to have it analyzed."
)


def fit_summary(met: int, scored: int, gaps: Sequence[Gap], matched: bool = True) -> str:
    """One line, as in `Meets 7 of 9 requirements; missing: Kubernetes (required)`. The con is
    the first gap, which `gap_entries` already put first because it matters most. With nothing
    scored, a job that was matched says its posting lists no requirements; one never matched
    (the user cannot apply to it) says nothing."""
    if not scored:
        return NO_REQUIREMENTS if matched else ""
    pro = f"Meets {met} of {scored} requirements"
    return f"{pro}; {_gap_text(gaps[0])}" if gaps else pro


def fit_badges(seniority: str | None, gaps: Sequence[Gap]) -> list[str]:
    """Seniority, then each asked qualifier that alone made a listed skill partial. The first
    gap is left out: the pro/con line already says it."""
    seniority_text = SENIORITY_TEXT.get(seniority or "")
    badges = [seniority_text] if seniority_text else []
    badges += [_gap_text(gap) for gap in gaps[1:] if _only_the_qualifier(gap)]
    return badges


def _only_the_qualifier(gap: Gap) -> bool:
    return gap.reason == "listed_without_level" and bool(gap.qualifier)


def _gap_text(gap: Gap) -> str:
    if gap.level == "missing":
        return f"missing: {gap.text}" + (" (required)" if gap.required == "required" else "")
    if gap.reason in ("years_short", "relevant_years_short") and gap.years is not None:
        return f"{gap.text}: {_years(gap.years)} of {_years(gap.min_years)} years"
    if gap.reason == "years_not_shown":
        return f"{gap.text}: your CV does not show how many years"
    if _only_the_qualifier(gap):
        return f'{gap.text}: asks for "{gap.qualifier}", your CV only lists it'
    return f"partly: {gap.text}"


def _years(value: float) -> str:
    """2.6667 -> "2.7", 5.0 -> "5"."""
    return f"{round(value, 1):g}"
