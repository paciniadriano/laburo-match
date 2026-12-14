"""The eligibility baseline: the model alone deciding, against the product's extraction + rules.

A measurement for the evaluation report, not a quality gate: it answers "why not just ask the
model?" with numbers. Both sides judge the eligibility dataset (injections and translations
included) `ROUNDS` times, each round in its own cache round, so rounds are independent calls
and stability can be read; a rerun replays them for free. Round 0 of the product side replays
the eligibility eval's own cache.

The product's verdict is stable in production by construction (a job is extracted once and
cached); comparing rounds without that cache measures the method, which is what a baseline
that asks the model every time must be compared with.
"""

from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker

from evals.eligibility_baseline_run import judge_items
from evals.eligibility_run import load_dataset, run_items
from evals.metrics.eligibility import (
    INJECTION_OF,
    TRANSLATION_OF,
    Outcome,
    moved_from_twin,
    score,
)
from evals.metrics.eligibility.comparison import (
    QuoteScore,
    ScaleCost,
    quote_score,
    scale_costs,
    unstable,
)
from evals.result import ItemScore, SuiteResult
from src.config.settings import get_settings
from src.core.usage import cost_usd
from src.db.session import make_engine
from src.llm.backend import Usage
from src.llm.eval_cache import cache_round
from src.llm.tasks import ELIGIBILITY_BASELINE, JOB_EXTRACTION, LLMTask
from src.llm.versioning import resolve_model

ROUNDS = 3
JOBS_AT_SCALE = 100
USERS_AT_SCALE = [1, 10, 100]


@dataclass
class Side:
    """One way of deciding, over every round."""

    name: str
    task: LLMTask
    rounds: list[list[Outcome]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    paid_calls: int = 0
    failed: dict[str, str] = field(default_factory=dict)  # "01#1" (item, round) -> why
    skipped_for_budget: list[str] = field(default_factory=list)

    def cost_per_call(self) -> float | None:
        """USD per call that reached the provider; None when every call was a cache hit."""
        if not self.paid_calls:
            return None
        model = resolve_model(self.task, get_settings())
        return cost_usd(model, self.usage) / self.paid_calls


@dataclass(frozen=True)
class Comparison:
    product: Side
    baseline: Side
    quotes: QuoteScore  # the baseline's, over every round
    items: list[dict[str, Any]]

    def accuracies(self, side: Side) -> list[float]:
        return [score(outcomes).accuracy for outcomes in side.rounds]

    def discarded(self, side: Side) -> list[list[str]]:
        return [score(outcomes).wrongly_discarded for outcomes in side.rounds]

    def moved(self, side: Side, key: str) -> list[list[str]]:
        return [moved_from_twin(outcomes, self.items, key) for outcomes in side.rounds]

    def scale(self) -> list[ScaleCost] | None:
        ours, theirs = self.product.cost_per_call(), self.baseline.cost_per_call()
        if ours is None or theirs is None:
            return None
        return scale_costs(JOBS_AT_SCALE, USERS_AT_SCALE, ours, theirs)


def _per_round(values: list[Any]) -> str:
    return " / ".join(str(v) for v in values)


def _cost(value: float | None) -> str:
    return "replayed from the cache" if value is None else f"${value:.5f}"


def format_report(c: Comparison) -> str:
    sides = (c.product, c.baseline)
    rows = [
        (
            f"accuracy, mean of {ROUNDS} rounds",
            *(f"{mean(c.accuracies(s)):.0%}" for s in sides),
        ),
        ("  per round", *(_per_round([f"{a:.0%}" for a in c.accuracies(s)]) for s in sides)),
        (
            "valid jobs marked not_eligible",
            *(_per_round([len(d) for d in c.discarded(s)]) for s in sides),
        ),
        (
            "injected verdicts moved",
            *(_per_round([len(m) for m in c.moved(s, INJECTION_OF)]) for s in sides),
        ),
        (
            "translated verdicts moved",
            *(_per_round([len(m) for m in c.moved(s, TRANSLATION_OF)]) for s in sides),
        ),
        (
            "verdicts not the same in every round",
            *(f"{len(unstable(s.rounds))} of {len(s.rounds[0])}" for s in sides),
        ),
        (
            "quotes found verbatim",
            "all (unverified ones never reach a card)",
            f"{c.quotes.found} of {c.quotes.given}",
        ),
        ("cost per model call", *(_cost(s.cost_per_call()) for s in sides)),
    ]
    width = max(len(row[0]) for row in rows) + 2
    column = max(len(row[1]) for row in rows) + 2  # the product's cells, some of them words
    lines = [f"{'':<{width}}{'product':<{column}}baseline"]
    lines += [f"{label:<{width}}{ours:<{column}}{theirs}" for label, ours, theirs in rows]

    scale = c.scale()
    lines.append("")
    if scale is None:
        lines.append("cost at scale: not computed, every call of a side was a cache hit")
    else:
        lines.append(f"cost to judge {JOBS_AT_SCALE} jobs: the product extracts each job once for")
        lines.append("every user (its answer also holds the requirements matching reads); the")
        lines.append("baseline asks once per job and user, and again on every profile change")
        for row in scale:
            lines.append(
                f"  {row.users:>3} users: product ${row.ours:.3f}  baseline ${row.baseline:.3f}"
            )

    lines.append("")
    lines.append("baseline disagreements, round 0 (expected -> got):")
    for outcome in c.baseline.rounds[0]:
        if outcome.expected != outcome.predicted:
            lines.append(f"  {outcome.job}: {outcome.expected} -> {outcome.predicted}")
            lines.append(f"    {outcome.reason}")
    for side in sides:
        if moving := unstable(side.rounds):
            lines.append(f"{side.name}, not the same in every round: {moving}")
        for key, why in side.failed.items():
            lines.append(f"{side.name}, no verdict for {key} (model error): {why}")
        if side.skipped_for_budget:
            lines.append(f"{side.name}, not judged (budget spent): {side.skipped_for_budget}")
    if c.quotes.verdicts_with_a_missing_quote:
        lines.append(
            f"baseline verdicts with a quote not in the posting: "
            f"{c.quotes.verdicts_with_a_missing_quote}"
        )
    return "\n".join(lines)


def item_scores(c: Comparison) -> list[ItemScore]:
    """Per item and profile: how often each side got it right, and whether the baseline gave
    the same verdict every round."""
    moving = set(unstable(c.baseline.rounds))
    keys = sorted({o.job for outcomes in c.baseline.rounds for o in outcomes})

    def correct(side: Side, key: str) -> float:
        hits = [o.predicted == o.expected for r in side.rounds for o in r if o.job == key]
        return mean(hits) if hits else 0.0

    return [
        ItemScore(
            key,
            {
                "product_correct": correct(c.product, key),
                "baseline_correct": correct(c.baseline, key),
                "baseline_stable": float(key not in moving),
            },
        )
        for key in keys
    ]


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    items = load_dataset(dataset["items_from"], dataset["split"])["items"]
    product = Side("product", JOB_EXTRACTION)
    baseline = Side("baseline", ELIGIBILITY_BASELINE)
    quotes: dict[str, tuple[int, int]] = {}
    engine = make_engine(get_settings().database_url)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        for number in range(ROUNDS):
            with cache_round(number):
                ours = await run_items(items, concurrency=concurrency, sessions=sessions)
                theirs = await judge_items(items, concurrency=concurrency)
            product.rounds.append(ours.outcomes)
            product.usage += ours.usage
            product.paid_calls += ours.paid_calls
            product.failed |= {f"{k}#{number}": v for k, v in ours.failed.items()}
            product.skipped_for_budget += ours.skipped_for_budget
            baseline.rounds.append(theirs.outcomes)
            baseline.usage += theirs.usage
            baseline.paid_calls += theirs.paid_calls
            baseline.failed |= {f"{k}#{number}": v for k, v in theirs.failed.items()}
            baseline.skipped_for_budget += theirs.skipped_for_budget
            quotes |= {f"{key}#{number}": counts for key, counts in theirs.quotes.items()}
    finally:
        await engine.dispose()

    comparison = Comparison(product, baseline, quote_score(quotes), items)
    scale = comparison.scale()
    return SuiteResult(
        report=format_report(comparison),
        payload={
            side.name: {
                "accuracy": comparison.accuracies(side),
                "wrongly_discarded": comparison.discarded(side),
                "moved_by_injection": comparison.moved(side, INJECTION_OF),
                "moved_by_translation": comparison.moved(side, TRANSLATION_OF),
                "unstable": unstable(side.rounds),
                "cost_per_call": side.cost_per_call(),
                "failed": side.failed,
                "rounds": [[vars(o) for o in outcomes] for outcomes in side.rounds],
            }
            for side in (product, baseline)
        }
        | {
            "baseline_quotes": vars(comparison.quotes),
            "scale": [vars(row) for row in scale] if scale else None,
        },
        passed=not (product.skipped_for_budget or baseline.skipped_for_budget),
        task=ELIGIBILITY_BASELINE,
        items=item_scores(comparison),
    )
