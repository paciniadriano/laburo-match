"""The `ask_posting` eval: questions about recorded postings through the product's `job_qa` call
and its quote check, against hand labels.

Jobs are built in memory as the search would store them: a recorded Get on Board or Google Jobs
posting goes through its adapter, so the source's own fields (pay, where candidates may live, the
office) reach the model as the block production shows; a pasted text is cleaned and split as
`analyze_posting` does. No database: the answer depends only on the job and the question.

Each run asks the model again in its own cache round, as the matching eval does, so stability
is measured and a rerun replays for free.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from evals.eligibility_run import REPO_ROOT
from evals.metrics.ask_posting import Outcome, format_report, item_scores, score
from evals.result import SuiteResult
from src import llm
from src.app.jobs.pasted import clean_pasted_text, split_title
from src.app.jobs.qa import MAX_QUOTES, qa_input, verify_answer
from src.config.constants import PASTED_SOURCE
from src.core.errors import BudgetExceededError, LLMOutputError
from src.db.models import Job
from src.llm.eval_cache import cache_round
from src.llm.tasks import JOB_QA
from src.models.posting_qa import PostingAnswer
from src.sources import getonbrd, google_jobs
from src.sources.base import SourceJob

RUNS = 3


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    jobs = {name: load_job(posting) for name, posting in dataset["postings"].items()}
    items = dataset["items"]

    runs: list[dict[str, Outcome]] = []
    for number in range(RUNS):
        with cache_round(number):
            runs.append(await one_run(items, jobs, concurrency))

    scores = score(items, runs)
    return SuiteResult(
        report=format_report(scores, items, runs),
        payload={
            "correct": scores.correct,
            "invented": scores.invented,
            "missing_facts": scores.missing_facts,
            "quotes_not_as_labelled": scores.wrong_place,
            "failed": scores.failed,
            "proposed_quotes": scores.proposed_quotes,
            "kept_quotes": scores.kept_quotes,
            "same_status": scores.same_status,
            "runs": [
                {
                    key: {"status": o.status, "answer": o.answer, "quotes": list(o.quotes)}
                    for key, o in outcomes.items()
                }  # fmt: skip
                for outcomes in runs
            ],
        },
        passed=scores.passed,
        task=JOB_QA,
        items=item_scores(items, runs),
    )


def load_job(posting: dict[str, str]) -> Job:
    """A recorded posting as its adapter stores it, or a pasted text as `analyze_posting` does."""
    path = REPO_ROOT / posting["fixture"]
    if "external_id" not in posting:
        title, body = split_title(clean_pasted_text(path.read_text()))
        return Job(source=PASTED_SOURCE, title=title, raw_text=body)
    found = _recorded(path, posting["external_id"])
    return Job(
        source=found.source,
        title=found.title,
        raw_text=found.body,
        modality=found.modality,
        residence_text=found.residence_text,
        office_text=found.office_text,
        salary_text=found.salary_text,
        employment_type=found.employment_type,
        declared_text=found.declared_details,
    )


def _recorded(path: Path, external_id: str) -> SourceJob:
    answer = json.loads(path.read_text())
    if "getonbrd" in path.parts:
        parsed = [getonbrd.parse_job(item) for item in answer["data"]]
        jobs = [job for job in parsed if job is not None]
    else:
        jobs, _ = google_jobs.read_answer(answer)
    return next(job for job in jobs if job.external_id == external_id)


async def one_run(
    items: list[dict[str, Any]], jobs: dict[str, Job], concurrency: int
) -> dict[str, Outcome]:
    limit = asyncio.Semaphore(concurrency)

    async def ask(item: dict[str, Any]) -> tuple[str, Outcome]:
        async with limit:
            return item["key"], await ask_one(jobs[item["job"]], item["question"])

    return dict(await asyncio.gather(*(ask(item) for item in items)))


async def ask_one(job: Job, question: str) -> Outcome:
    """The product's call and check (`answer_question` without its database session)."""
    try:
        result = await llm.run(JOB_QA.name, qa_input(job, question))
    except BudgetExceededError:
        return Outcome(None, error="not asked: budget spent")
    except LLMOutputError as error:
        return Outcome(None, error=f"failed: {type(error).__name__}")
    proposed = result.output
    assert isinstance(proposed, PostingAnswer)
    kept = verify_answer(proposed, job)
    # The quotes code finds, whatever status it then settles on.
    found = verify_answer(proposed.model_copy(update={"status": "answered"}), job)
    return Outcome(
        kept.status,
        answer=kept.answer,
        quotes=tuple(kept.quotes),
        proposed_quotes=len(proposed.quotes[:MAX_QUOTES]),
        found_quotes=len(found.quotes),
    )
