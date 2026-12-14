"""The drafts eval: the product's draft workflow on a few postings, for the sample profile.

The path is the tool's, without the database: requirements written by hand (the matching
dataset's, or the item's own) -> the product's split, linking and levels -> `draft_context`
with the sample CV's text, read as the upload reads it -> `draft_workflow` (write, checks
and edits, safety net) on an in-memory checkpointer with no time limit -> the CV additions code
finds. What is measured is in `evals/metrics/drafts`; the drafts themselves are written to a
Markdown file next to the results, because a person reading them is half of this eval.

With `style_examples` in the dataset (letters the candidate approved for other jobs), each
posting is drafted twice, without and with them (`+s`), so the reader compares the pairs: style
has no yes/no check, and the truthfulness gate holds for both.

Each run asks the model again in its own cache round, as the matching eval does, so how often
the net fires is seen over independent drafts, and a rerun replays them for free.
"""

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from client.display import format_suggestion
from evals.eligibility_run import REPO_ROOT, load_dataset, load_posting
from evals.metrics.drafts import DraftOutcome, DraftScores, format_report, item_scores, score
from evals.result import SuiteResult
from evals.suites.matching import DatasetJob, jobs_of, sample_evidence, split_and_link
from src.app.drafting.checks import check_draft
from src.app.drafting.graph import draft_workflow
from src.app.drafting.inputs import DraftContext, draft_context
from src.app.drafting.letter import letter_text
from src.app.drafting.result import additions_of, draft_result
from src.app.matching.match import level_requirements
from src.app.matching.split import requirement_key
from src.app.profile.cv.intake import read_cv_pages
from src.db.models import Evidence, Job
from src.llm.eval_cache import cache_round
from src.llm.tasks import DRAFT_WRITE
from src.models.drafting import DraftContent
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle

RUNS = 3
STYLE = WritingStyle()  # the default style: the guidelines alone
WITH_EXAMPLES = "+s"  # the job name's suffix for a draft written with the style examples


@dataclass(frozen=True)
class DraftPosting:
    name: str
    why: str
    job: Job
    requirements: DatasetJob


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    sample = json.loads((REPO_ROOT / dataset["profile_evidence"]).read_text())
    evidence = sample_evidence(sample)
    today = date.fromisoformat(sample["as_of"])
    pages, _ = await read_cv_pages((REPO_ROOT / dataset["cv"]).read_bytes())
    cv_text = "\n".join(pages)  # as the upload stores it
    postings = load_postings(dataset)
    examples = [
        (example["language"], (REPO_ROOT / example["file"]).read_text().strip())
        for example in dataset.get("style_examples", [])
    ]

    outcomes: list[DraftOutcome] = []
    shown: dict[tuple[str, int], str] = {}
    for number in range(RUNS):
        with cache_round(number):
            drafts = await one_run(
                postings,
                evidence,
                cv_text,
                dataset["cv_language"],
                today,
                number,
                concurrency,
                examples,
            )
        for outcome, text in drafts:
            outcomes.append(outcome)
            shown[(outcome.job, number)] = text

    scores = score(outcomes)
    return SuiteResult(
        report=format_report(scores),
        payload={"drafts": [_payload(o) for o in scores.outcomes]},
        passed=scores.passed,
        task=DRAFT_WRITE,
        readable=readable(scores, postings, shown),
        items=item_scores(scores.outcomes),
    )


def load_postings(dataset: dict[str, Any]) -> list[DraftPosting]:
    """Each item's posting as a job, with its hand-written requirements. A posting is read as
    the eligibility eval reads it, so a recorded source answer (`external_id`, the test split's
    Google Jobs posting) works as a fixture file does."""
    shared = jobs_of(load_dataset(dataset["requirements_from"], dataset["split"])["items"])
    postings: list[DraftPosting] = []
    for item in dataset["items"]:
        text = load_posting(item).text.strip()
        own = [{**requirement, "job": item["job"]} for requirement in item.get("requirements", [])]
        job = Job(
            id=uuid4(),
            title=text.splitlines()[0],
            company=item["company"],
            language=item["language"],
            raw_text=text,
        )
        requirements = jobs_of(own)[item["job"]] if own else shared[item["job"]]
        postings.append(DraftPosting(item["job"], item["why"], job, requirements))
    return postings


async def one_run(
    postings: list[DraftPosting],
    evidence: list[Evidence],
    cv_text: str,
    cv_language: str,
    today: date,
    number: int,
    concurrency: int,
    examples: list[tuple[str, str]],  # (language, letter)
) -> list[tuple[DraftOutcome, str]]:
    """Level every posting's requirements, then write every draft at once: without the style
    examples, and with them when there are any, the posting's language first as the product
    orders them."""
    groups, links = await split_and_link(
        {p.name: p.requirements for p in postings}, evidence, concurrency
    )

    variants = [("", False), (WITH_EXAMPLES, True)] if examples else [("", False)]

    async def one(posting: DraftPosting, suffix: str, styled: bool) -> tuple[DraftOutcome, str]:
        requirements = posting.requirements.requirements
        job_groups = groups[posting.name]
        levels = level_requirements(requirements, job_groups, links, evidence, today)
        atoms = [
            job_groups[key].atoms if (key := requirement_key(index)) in job_groups else []
            for index in range(len(requirements))
        ]
        ordered = sorted(examples, key=lambda example: example[0] != posting.job.language)
        # The product reads the sign-off from the stored letter's field; these are text files,
        # so it is the line above the name.
        sign_off = (
            _sign_off(ordered[0][1]) if styled and ordered[0][0] == posting.job.language else ""
        )
        context = draft_context(
            posting.job,
            requirements,
            atoms,
            levels,
            evidence,
            STYLE,
            cv_text,
            cv_language,
            today,
            [text for _, text in ordered] if styled else [],
            sign_off,
        )
        outcome = await write_draft(posting.name + suffix, number, context, styled, sign_off)
        return outcome, render(posting, levels, outcome)

    drafts = [one(posting, *variant) for posting in postings for variant in variants]
    return list(await asyncio.gather(*drafts))


def _sign_off(letter: str) -> str:
    """An example letter's sign-off: the line above the name, its last line."""
    lines = [line.strip() for line in letter.splitlines() if line.strip()]
    return lines[-2] if len(lines) >= 2 else ""


async def write_draft(
    name: str,
    number: int,
    context: DraftContext,
    styled: bool = False,
    sign_off: str = "",
    style: WritingStyle = STYLE,
) -> DraftOutcome:
    """One first draft through the product's workflow, and the re-check of what it returned."""
    workflow = draft_workflow(InMemorySaver(), context, style, lambda: True)
    config = RunnableConfig(configurable={"thread_id": f"{name}:{number}"})
    started = time.monotonic()
    try:
        output = await workflow.ainvoke(
            {"previous": None, "feedback": ""}, config, durability="sync"
        )
    except Exception as error:  # a failed draft is a result of the eval, not its crash
        seconds = time.monotonic() - started
        return DraftOutcome(name, number, None, [], 0, seconds, repr(error), styled, sign_off)
    output["additions"] = additions_of(context)
    final = DraftContent.model_validate(output["content"])
    untrue = [f.rule for f in check_draft(final, context, style) if f.truthfulness]
    words = len(letter_text(final).split())
    seconds = time.monotonic() - started
    return DraftOutcome(name, number, output, untrue, words, seconds, "", styled, sign_off)


# --- what the reader reads ---------------------------------------------------------------------


def render(posting: DraftPosting, levels: list[RequirementLevel], outcome: DraftOutcome) -> str:
    """One draft as the user would see it, then what the checks, the editor and the net did."""
    styled = " — with style examples" if outcome.job.endswith(WITH_EXAMPLES) else ""
    title = f"{posting.job.title} ({posting.job.company}) — run {outcome.run + 1}{styled}"
    lines = [f"### {title}", ""]
    if outcome.output is None:
        return "\n".join([*lines, f"FAILED: {outcome.error}", ""])
    lines += ["Levels the draft was written from:", ""]
    lines += [
        f"- {requirement.text}: **{level.level}**"
        + (f" (missing: {', '.join(level.missing)})" if level.missing else "")
        for requirement, level in zip(posting.requirements.requirements, levels, strict=True)
    ]
    shown = draft_result(posting.job, outcome.output, "")
    lines += ["", "**Letter**", "", shown.letter, ""]
    for answer in shown.answers:
        lines += [f"**Q: {answer.question}**", "", answer.answer, ""]
    if shown.cv_suggestions:
        lines += ["**CV suggestions**", "", *map(format_suggestion, shown.cv_suggestions), ""]
    lines += _found("The net deleted", outcome.removed)
    for number, version in enumerate(outcome.checked):
        name = "Writer's draft" if number == 0 else f"After edit {number}"
        lines += _found(f"{name}, checks failed", version)
    lines += _found("Form rules still failing", outcome.output["form_failures"])
    first = DraftContent.model_validate(outcome.output["first_draft"])
    first_letter = letter_text(first)
    if first_letter != shown.letter:
        lines += ["<details><summary>Writer's letter before any edit</summary>", ""]
        lines += [first_letter, "", "</details>", ""]
    return "\n".join(lines)


def _found(title: str, found: list[dict[str, str]]) -> list[str]:
    if not found:
        return []
    return [
        f"**{title}**",
        "",
        *(f"- `{f['rule']}` {f['where']}: {f['problem']}" for f in found),
        "",
    ]


def readable(
    scores: DraftScores, postings: list[DraftPosting], shown: dict[tuple[str, int], str]
) -> str:
    """Every job's first run in full (and next to it, the one with style examples); the other
    runs below, for the net's and editor's work."""
    parts = ["# Drafts eval", ""]
    for posting in postings:
        parts += [f"## {posting.name}: {posting.why}", "", shown.get((posting.name, 0), "")]
        parts += [shown.get((posting.name + WITH_EXAMPLES, 0), "")]
    parts += ["# Other runs", ""]
    parts += [text for (_, number), text in sorted(shown.items()) if number > 0]
    return "\n".join(parts)


def _payload(outcome: DraftOutcome) -> dict[str, Any]:
    return {
        "job": outcome.job,
        "run": outcome.run,
        "seconds": round(outcome.seconds, 1),
        "letter_words": outcome.letter_words,
        "truth_after_net": outcome.truth_after_net,
        "error": outcome.error,
        "output": outcome.output,
    }
