"""The words a card shows about fit: one pro/con line and short badges.

Built in code from what screening stored (counts, gaps) and the job's own fields (the level its
site lists), so the card costs no LLM
call and says the same thing every time. The full requirements table is `explain_match`'s job;
the card only answers "how well, and what is short?". A person decides by named gaps ("no
Django, but Python"), so the line names the parts that are short rather than quoting the first
requirement whole (2026-12-16, the user's blind labels).
"""

from collections.abc import Iterable, Sequence
from typing import cast

from src.app.matching.split import atom_key
from src.config.data.seniority import LEVEL_WORDS, title_levels
from src.models.matching import Gap
from src.models.profile import Seniority

# Names on one card line: more is a list nobody scans; `explain_match` shows them all.
MAX_NAMED_GAPS = 3
_YEARS_SHORT = ("years_short", "relevant_years_short")


# A matched job with nothing to score: in practice an aggregator's summary of a paragraph,
# whose whole posting is behind its link. Said, so the host never invents "not calculated yet".
NO_REQUIREMENTS = (
    "The posting lists no requirements to compare with your profile: open its link to read "
    "it whole, and paste it here to have it analyzed."
)


def fit_summary(met: int, scored: int, gaps: Sequence[Gap], matched: bool = True) -> str:
    """One line, as in `Meets 2 and partly 2 of 4 requirements; missing: Django, Tailwind CSS`.

    The count says the partial requirements too: the band credits them half, and "Meets 1 of
    5" next to a Medium band read as a contradiction. The con names what is short (`named_gaps`);
    with no name short, the first gap as `gap_entries` ordered it, the one that matters most.
    With nothing scored, a job that was matched says its posting lists no requirements; one
    never matched (the user cannot apply to it) says nothing."""
    if not scored:
        return NO_REQUIREMENTS if matched else ""
    partly = sum(gap.level == "partial" for gap in gaps)
    pro = (
        f"Meets {met}" + (f" and partly {partly}" if partly else "") + f" of {scored} requirements"
    )
    if not gaps:
        return pro
    return f"{pro}; {named_gaps(gaps) or _gap_text(gaps[0])}"


def named_gaps(gaps: Sequence[Gap]) -> str:
    """The names short in the required and unspecified requirements, at most `MAX_NAMED_GAPS`:
    the missing ones first, then the ones the CV only lists or shows for fewer years than
    asked ("missing: Django; partly: React (2.7 of 5 years)"). Only names, which the split
    writes with capitals ("Tailwind CSS"): an activity reads badly as a part ("engineering
    lead management"), so a job short only of activities keeps the first gap's words. ""
    when nothing named is short."""
    asked = [gap for gap in gaps if gap.required != "nice_to_have"]
    missing = _names(part for gap in asked for part in gap.missing)
    seen = {atom_key(name) for name in missing}
    partly = [
        name for name in _names(_partial_parts(asked)) if atom_key(name.split(" (")[0]) not in seen
    ]
    missing = missing[:MAX_NAMED_GAPS]
    partly = partly[: MAX_NAMED_GAPS - len(missing)]
    shown = ([f"missing: {', '.join(missing)}"] if missing else []) + (
        [f"partly: {', '.join(partly)}"] if partly else []
    )
    return "; ".join(shown)


def _partial_parts(gaps: Iterable[Gap]) -> Iterable[str]:
    for gap in gaps:
        yield from gap.listed_only
        if gap.reason in _YEARS_SHORT and gap.years is not None:
            yield f"{gap.text} ({_years(gap.years)} of {_years(gap.min_years)} years)"


def _names(parts: Iterable[str]) -> list[str]:
    """Names, each once (React = react = React.js): every word of a name starts with a capital,
    a digit or a symbol, joining words aside ("Tailwind CSS", "Microsoft 365", "Ruby on Rails");
    a part whose first word alone is an acronym is an activity ("AWS service design", "DevOps
    experience operating production services")."""
    names: dict[str, str] = {}
    for part in parts:
        if _is_name(part.split(" (")[0]):
            names.setdefault(atom_key(part.split(" (")[0]), part)
    return list(names.values())


_JOINING_WORDS = frozenset({"and", "for", "of", "on", "de", "y", "e"})


def _is_name(text: str) -> bool:
    words = text.split()
    return bool(words) and all(
        not word[:1].isalpha() or word[:1].isupper() or word in _JOINING_WORDS for word in words
    )


def level_badges(title: str, declared: str | None) -> list[str]:
    """The level the job site lists ("Seniority: Mid-level"), only when the title names none:
    a title's level is already on the card. Named, never compared with the user's: the person
    reads the level and decides (user decision, 2026-12-17), and the model's reading of the
    text is never shown, since it was wrong in 3 of the 8 jobs it called junior only."""
    if not declared or title_levels(title):
        return []
    words = LEVEL_WORDS.get(cast(Seniority, declared))
    return [f"Seniority: {words[:1].upper()}{words[1:]}"] if words else []


def fit_badges(gaps: Sequence[Gap]) -> list[str]:
    """Each asked qualifier that alone made a listed skill partial. The first gap is left out:
    the pro/con line already says it."""
    return [_gap_text(gap) for gap in gaps[1:] if _only_the_qualifier(gap)]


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
