"""Why a search left jobs out, in sentences a person can act on.

Totals by reason ("too_old: 40") say nothing a person can act on. Each reason is named with the
profile's own values, and when the profile can change it, with the exact words that change it:
"raise the maximum age" is ambiguous (user decision, 2026-12-15), "also show postings up to 90
days old" is not. Reasons the profile cannot change say so, without inventing a lever. Every
finished search says them all; one that left no job open leads with the main one.
"""

from collections.abc import Callable

from src.app.profile.store import JudgingProfile
from src.config.constants import AVOIDED_STACK
from src.config.data.seniority import RANK
from src.models.profile import Modality, Seniority

# A duplicate's opening is shown through the posting that was kept, so it never explains an
# empty search.
_NOT_A_REASON = {"duplicate"}
# How much further back the suggested lever looks: a month more of postings.
_EXTRA_AGE_DAYS = 30
_TOWARDS_AN_OFFICE: tuple[Modality, ...] = ("hybrid", "onsite")
_MODALITY_WORDS: dict[Modality, str] = {"remote": "remote", "hybrid": "hybrid", "onsite": "on-site"}
_LEVEL_WORDS: dict[Seniority, str] = {
    "intern": "intern",
    "junior": "junior",
    "mid": "mid-level",
    "senior": "senior",
    "staff": "staff",
    "lead": "lead",
}


def discard_lines(
    discarded: dict[str, int], profile: JudgingProfile, default_max_age_days: int
) -> list[str]:
    """One sentence per reason jobs were left out, most jobs first (ties keep their order)."""
    reasons = [
        (reason, n)
        for reason, n in discarded.items()
        if n and reason not in _NOT_A_REASON and reason in _EXPLAIN
    ]
    reasons.sort(key=lambda pair: -pair[1])
    return [_EXPLAIN[reason](n, profile, default_max_age_days) for reason, n in reasons]


def empty_search_hint(
    discarded: dict[str, int], profile: JudgingProfile, default_max_age_days: int
) -> str:
    """One sentence for the host: the main reason no job is left, and what would change it.
    Empty when nothing was discarded for a reason worth naming."""
    lines = discard_lines(discarded, profile, default_max_age_days)
    if not lines:
        return ""
    return (
        " No job of this search is open to the user. Tell them the main reason in their words, "
        f"with these values: {lines[0]}"
    )


def _too_old(count: int, profile: JudgingProfile, default_max_age_days: int) -> str:
    days = profile.exclusions.max_job_age_days or default_max_age_days
    return (
        f"{count} were published more than {days} days ago, and many of those are closed. To see "
        f"them anyway, they can say 'also show postings up to {days + _EXTRA_AGE_DAYS} days old'."
    )


def _modality(count: int, profile: JudgingProfile, _: int) -> str:
    accepted: list[Modality] = profile.constraints.accepted_modalities or ["remote"]
    words = " or ".join(_MODALITY_WORDS[modality] for modality in accepted)
    # The next step towards an office: hybrid first, on-site only for someone already hybrid.
    missing: Modality | None = next((m for m in _TOWARDS_AN_OFFICE if m not in accepted), None)
    lever = (
        f" If they would work from an office, they can say 'I also accept "
        f"{_MODALITY_WORDS[missing]} jobs' (they will be asked where)."
        if missing
        else ""
    )
    return f"{count} ask for a way of working their profile does not accept (only {words}).{lever}"


def _below_seniority(count: int, profile: JudgingProfile, _: int) -> str:
    floor = profile.exclusions.min_seniority
    if floor is None:
        return f"{count} have a title that asks for a lower level than they want."
    below = _level_below(floor)
    lever = f" To see them, they can say 'also show {_LEVEL_WORDS[below]} jobs'." if below else ""
    return (
        f"{count} have a title that asks for a level below {_LEVEL_WORDS[floor]}, the lowest "
        f"they want.{lever}"
    )


def _excluded_company(count: int, profile: JudgingProfile, _: int) -> str:
    return _excluded(count, "are from employers they excluded", profile.exclusions.companies)


def _excluded_keyword(count: int, profile: JudgingProfile, _: int) -> str:
    return _excluded(count, "mention words they excluded", profile.exclusions.keywords)


def _avoided_stack(count: int, profile: JudgingProfile, _: int) -> str:
    names = list(profile.avoided_stack)
    if not names:
        return f"{count} require a technology they said they do not want to work with."
    return (
        f"{count} require technologies they said they do not want to work with "
        f"({', '.join(names)}). To see them, they can say 'show me jobs that require "
        f"{names[0]} too'."
    )


def _office_abroad(count: int, _profile: JudgingProfile, _: int) -> str:
    return (
        f"{count} are hybrid or on-site with every office in another country; nothing in their "
        "profile changes that."
    )


def _residence_abroad(count: int, _profile: JudgingProfile, _: int) -> str:
    return (
        f"{count} are remote only for people who live in other countries; nothing in their "
        "profile changes that."
    )


def _not_eligible(count: int, _profile: JudgingProfile, _: int) -> str:
    return (
        f"{count} ask for something their profile does not meet, each with its quote; they can "
        "say 'show me what you left out' to read them (list_jobs with status='filtered')."
    )


def _excluded(count: int, what: str, names: list[str] | None) -> str:
    if not names:
        return f"{count} {what}."
    return (
        f"{count} {what} ({', '.join(names)}). To see them, they can say 'stop excluding "
        f"{names[0]}'."
    )


def _level_below(level: Seniority) -> Seniority | None:
    """The highest level ranked under `level`: the one step a user would add back."""
    lower: list[Seniority] = [other for other in _LEVEL_WORDS if RANK[other] < RANK[level]]
    return max(lower, key=lambda other: RANK[other]) if lower else None


_EXPLAIN: dict[str, Callable[[int, JudgingProfile, int], str]] = {
    "too_old": _too_old,
    "modality": _modality,
    "below_seniority": _below_seniority,
    "excluded_company": _excluded_company,
    "excluded_keyword": _excluded_keyword,
    AVOIDED_STACK: _avoided_stack,
    "office_abroad": _office_abroad,
    "residence_abroad": _residence_abroad,
    "not_eligible": _not_eligible,
}
