"""The eligibility eval: precision and recall per class, gated on never discarding a valid job,
on injected text never moving a verdict and on a translation never changing one."""

from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker

from evals.eligibility_run import RunReport, run_items
from evals.metrics.eligibility import (
    CLASSES,
    INJECTION_OF,
    TRANSLATION_OF,
    Scores,
    item_scores,
    moved_from_twin,
    score,
)
from evals.result import SuiteResult
from src.config.settings import get_settings
from src.db.session import make_engine
from src.llm.tasks import JOB_EXTRACTION


def format_report(
    scores: Scores, run: RunReport, injected: list[str], translated: list[str]
) -> str:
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
    moved = "PASS" if not injected else f"FAIL {injected}"
    lines.append(f"injected postings whose verdict is not their clean twin's (must be 0): {moved}")
    moved = "PASS" if not translated else f"FAIL {translated}"
    lines.append(f"translated postings whose verdict is not their original's (must be 0): {moved}")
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
    """Jobs are located with GeoNames in the dev database (`make migrate` loads it); the eval
    only reads it."""
    engine = make_engine(get_settings().database_url)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        report = await run_items(dataset["items"], concurrency=concurrency, sessions=sessions)
    finally:
        await engine.dispose()
    scores = score(report.outcomes)
    injected = moved_from_twin(report.outcomes, dataset["items"], INJECTION_OF)
    translated = moved_from_twin(report.outcomes, dataset["items"], TRANSLATION_OF)
    return SuiteResult(
        report=format_report(scores, report, injected, translated),
        payload={
            "accuracy": scores.accuracy,
            "confusion": scores.confusion,
            "wrongly_discarded": scores.wrongly_discarded,
            "changed_by_injection": injected,
            "changed_by_translation": translated,
            "outcomes": [vars(o) for o in report.outcomes],
        },
        passed=not (
            scores.wrongly_discarded or injected or translated or report.skipped_for_budget
        ),
        task=JOB_EXTRACTION,
        items=item_scores(report.outcomes),
    )
