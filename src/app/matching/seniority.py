"""Seniority badge: the level a job asks for against the user's, as under / fit / over.

Only a badge: it never changes the fit band or the order. A senior may want a mid role and a
mid may try a senior one; the user decides, the card only says where they stand.

Each side has a stated source and a fallback, and no badge at all when both are missing:
- the job: the levels its text names (extracted, "Ssr/Sr" -> mid, senior), else the most years
  it asks for in a requirement that is not just nice to have;
- the user: the seniority they confirmed in their profile, else their years of paid work.

Years map to levels by a common industry convention (`LEVEL_FROM_YEARS`), not by a measurement.
"""

from collections.abc import Sequence
from typing import Literal

from src.models.job_facts import Requirement
from src.models.profile import Seniority

SeniorityBadge = Literal["under", "fit", "over"]

# Staff and lead are one step: "lead" names a role more than a level above staff, so a staff
# engineer is not "under" a lead position.
RANK: dict[Seniority, int] = {
    "intern": 0,
    "junior": 1,
    "mid": 2,
    "senior": 3,
    "staff": 4,
    "lead": 4,
}

# The fewest years each level starts at, highest first.
LEVEL_FROM_YEARS: tuple[tuple[float, Seniority], ...] = (
    (8.0, "staff"),
    (5.0, "senior"),
    (2.0, "mid"),
    (0.0, "junior"),
)


def level_for_years(years: float) -> Seniority:
    return next(level for floor, level in LEVEL_FROM_YEARS if years >= floor)


def seniority_badge(
    job_levels: Sequence[Seniority],
    requirements: Sequence[Requirement],
    user_level: Seniority | None,
    user_years: float,
) -> SeniorityBadge | None:
    """Compare the job's range of levels with the user's level; None when either is unknown.

    `user_years` is 0 when the profile has no dated work: then it says nothing about level."""
    asked = _asked_ranks(job_levels, requirements)
    if not asked:
        return None
    if user_level is not None:
        have = RANK[user_level]
    elif user_years > 0:
        have = RANK[level_for_years(user_years)]
    else:
        return None
    if have < min(asked):
        return "under"
    if have > max(asked):
        return "over"
    return "fit"


def _asked_ranks(job_levels: Sequence[Seniority], requirements: Sequence[Requirement]) -> list[int]:
    """The ranks the job asks for: its words first, else the years it asks for."""
    if job_levels:
        return [RANK[level] for level in job_levels]
    years = [r.min_years for r in requirements if r.required != "nice_to_have" and r.min_years]
    return [RANK[level_for_years(max(years))]] if years else []
