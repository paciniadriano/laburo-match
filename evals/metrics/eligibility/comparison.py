"""Scores that compare the product with the eligibility baseline: pure functions, no LLM."""

from dataclasses import dataclass

from evals.metrics.eligibility import Outcome


def unstable(rounds: list[list[Outcome]]) -> list[str]:
    """Items ("01@AR") whose verdict is not the same in every round. One missing from a round
    (the model failed) counts as unstable: the user would have seen nothing that time."""
    per_round = [{o.job: o.predicted for o in outcomes} for outcomes in rounds]
    keys: set[str] = set().union(*per_round)
    return sorted(key for key in keys if len({verdicts.get(key) for verdicts in per_round}) > 1)


@dataclass(frozen=True)
class QuoteScore:
    given: int
    found: int  # verbatim in the posting or the source's block
    verdicts_with_a_missing_quote: list[str]  # "01@AR": at least one quote not found


def quote_score(quotes: dict[str, tuple[int, int]]) -> QuoteScore:
    """`quotes` maps an item to (quotes given, quotes found)."""
    return QuoteScore(
        given=sum(given for given, _ in quotes.values()),
        found=sum(found for _, found in quotes.values()),
        verdicts_with_a_missing_quote=sorted(k for k, (g, f) in quotes.items() if f < g),
    )


@dataclass(frozen=True)
class ScaleCost:
    users: int
    ours: float  # USD: one extraction per job, shared by every user
    baseline: float  # USD: one call per job and user


def scale_costs(
    jobs: int, users: list[int], ours_per_job: float, baseline_per_call: float
) -> list[ScaleCost]:
    """What judging `jobs` jobs costs for each number of users. The product extracts a job
    once and compares each profile in code; the baseline asks the model for every profile, and
    again whenever a profile changes."""
    return [
        ScaleCost(count, jobs * ours_per_job, jobs * count * baseline_per_call) for count in users
    ]
