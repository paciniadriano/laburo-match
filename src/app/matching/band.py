"""The fit band of one job for one user: a weighted share of its requirements met.

Bands (High / Medium / Low), never a percentage: a percentage implies a precision the levels
do not have. Code computes it from the levels, so it changes the moment the evidence does.

- credit per level: met 1, partial 0.5, missing 0;
- weight per requirement: required 2, unspecified 1, nice to have 0.5;
- `not_assessable` requirements (soft skills, conditions, a language the code cannot read) are
  left out: they neither help nor hurt;
- any required requirement `missing` caps the band at Medium: a job that asks for something
  the user does not have is never shown as a High fit, however much else matches;
- no requirement left to score -> no band: a posting that asks for nothing measurable says
  nothing about fit.
"""

from collections.abc import Sequence
from typing import Literal

from src.models.job_facts import Necessity, Requirement
from src.models.matching import Level, RequirementLevel

FitBand = Literal["high", "medium", "low"]

CREDIT: dict[Level, float] = {"met": 1.0, "partial": 0.5, "missing": 0.0}
WEIGHT: dict[Necessity, float] = {"required": 2.0, "unspecified": 1.0, "nice_to_have": 0.5}
HIGH_FROM = 0.75
# Checked on the dev matching postings' hand labels: Highs scored 0.94 and 1.0, good Mediums
# 0.64-0.67, and two jobs missing their core skill (Contentful, Java/Spring) 0.50, which a cut
# at 0.45 had shown as Medium.
MEDIUM_FROM = 0.55


def fit_score(
    requirements: Sequence[Requirement], levels: Sequence[RequirementLevel]
) -> float | None:
    """The weighted share of credit, 0 to 1; None when no requirement can be scored."""
    earned = total = 0.0
    for requirement, level in zip(requirements, levels, strict=True):
        credit = CREDIT.get(level.level)
        if credit is None:  # not_assessable
            continue
        weight = WEIGHT[requirement.required]
        earned += credit * weight
        total += weight
    return earned / total if total else None


def fit_band(
    requirements: Sequence[Requirement], levels: Sequence[RequirementLevel]
) -> FitBand | None:
    """The band for `levels`, which come in the same order as `requirements`."""
    score = fit_score(requirements, levels)
    if score is None:
        return None
    band: FitBand = "high" if score >= HIGH_FROM else "medium" if score >= MEDIUM_FROM else "low"
    required_missing = any(
        requirement.required == "required" and level.level == "missing"
        for requirement, level in zip(requirements, levels, strict=True)
    )
    if band == "high" and required_missing:
        return "medium"
    return band
