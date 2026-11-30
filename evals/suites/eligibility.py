"""The eligibility eval: precision and recall per class, gated on never discarding a valid job."""

from typing import Any

from evals.eligibility_run import RunReport, run_items
from evals.metrics.eligibility import CLASSES, Scores, score
from evals.result import SuiteResult
from src.llm.tasks import JOB_EXTRACTION


def format_report(scores: Scores, run: RunReport) -> str:
    lines = [f"items judged: {scores.total}  accuracy: {scores.accuracy:.0%}"]
    if run.prefiltered:
        lines.append(f"discarded by the prefilter, no LLM call: {run.prefiltered}")
    lines.append("")
    lines.append(f"{'class':<14}{'precision':>10}{'recall':>9}{'support':>9}")
    for name in CLASSES:
        c = scores.per_class[name]
        precision = "n/a" if c.precision is None else f"{c.precision:.0%}"
        recall = "n/a" if c.recall is None else f"{c.recall:.0%}"
        lines.append(f"{name:<14}{precision:>10}{recall:>9}{c.support:>9}")
    lines.append("")
    lines.append("confusion (rows: expected, columns: predicted)")
    lines.append(f"{'':<14}" + "".join(f"{c:>14}" for c in CLASSES))
    for expected in CLASSES:
        row = "".join(f"{scores.confusion[expected][p]:>14}" for p in CLASSES)
        lines.append(f"{expected:<14}{row}")
    lines.append("")
    gate = "PASS" if not scores.wrongly_discarded else f"FAIL {scores.wrongly_discarded}"
    lines.append(f"valid jobs marked not_eligible (must be 0): {gate}")
    for outcome in run.outcomes:
        if outcome.expected != outcome.predicted:
            lines.append(
                f"  job {outcome.job}: expected {outcome.expected}, got {outcome.predicted}"
            )
            lines.append(f"    {outcome.reason}")
    if run.failed:
        lines.append(f"not judged (model error): {run.failed}")
    if run.skipped_for_budget:
        lines.append(f"not judged (budget spent): {run.skipped_for_budget}")
    return "\n".join(lines)


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    report = await run_items(dataset["items"], concurrency=concurrency)
    scores = score(report.outcomes)
    return SuiteResult(
        report=format_report(scores, report),
        payload={
            "accuracy": scores.accuracy,
            "confusion": scores.confusion,
            "wrongly_discarded": scores.wrongly_discarded,
            "outcomes": [vars(o) for o in report.outcomes],
        },
        passed=not scores.wrongly_discarded and not report.skipped_for_budget,
        task=JOB_EXTRACTION,
    )
