"""The profile_build eval: read each CV the way the server does and compare with hand labels.

PDF -> cleaned text (`read_cv_pages`, the upload's own path) -> `profile_build` (LLM) ->
`verify_cv_draft` (code). It measures both what the model proposed and what code kept. The gate
is the second one: no personal identifier may survive into stored evidence.
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from evals.eligibility_run import REPO_ROOT
from evals.metrics.profile_build import (
    AttributionScore,
    ExperienceScore,
    citizenships_match,
    draft_items,
    evidence_items,
    language_recall,
    leaks,
    quote_rate,
    score_attribution,
    score_experiences,
    skill_recall,
)
from evals.result import SuiteResult
from src import llm
from src.app.profile.cv.intake import read_cv_pages
from src.app.profile.cv_verify import verify_cv_draft
from src.config.constants import CV_TEXT_MAX_CHARS
from src.core import clock
from src.core.errors import BudgetExceededError, DomainError
from src.llm.tasks import PROFILE_BUILD
from src.models.cv_profile import CvProfileDraft


@dataclass
class CvScore:
    cv: str
    layout: str
    experiences: list[ExperienceScore]
    skills: tuple[int, int]
    missing_skills: list[str]
    languages: tuple[int, int]
    citizenships_ok: bool
    quotes: tuple[int, int]  # proposed items whose quote is in the CV
    leaked_by_model: list[str]  # in the raw draft: the prompt's quality
    leaked_kept: list[str]  # in the stored evidence: the gate
    attribution: AttributionScore | None = None  # only CVs labelled with technology lines


@dataclass
class Run:
    scores: list[CvScore] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    skipped_for_budget: list[str] = field(default_factory=list)


async def read_one(item: dict[str, Any]) -> CvScore:
    pages, document_date = await read_cv_pages((REPO_ROOT / item["cv"]).read_bytes())
    text = "\n".join(pages)[:CV_TEXT_MAX_CHARS]
    result = await llm.run(PROFILE_BUILD.name, text)
    draft = result.output
    assert isinstance(draft, CvProfileDraft)
    today = clock.now().date()
    verified = verify_cv_draft(draft, text, today=today, document_date=document_date)
    skills = skill_recall(item["skills"], verified.evidence)
    read = {s.name.casefold() for s in verified.evidence if s.kind == "skill"}
    return CvScore(
        cv=item["cv"],
        layout=item["layout"],
        experiences=score_experiences(item["experiences"], verified.evidence, today),
        skills=skills,
        missing_skills=[name for name in item["skills"] if name.casefold() not in read],
        languages=language_recall(item["languages"], verified.evidence),
        citizenships_ok=citizenships_match(
            item["citizenships"], verified.inferred.stated_citizenships
        ),
        quotes=quote_rate(draft, text),
        leaked_by_model=leaks(item["personal_identifiers"], draft_items(draft)),
        leaked_kept=leaks(item["personal_identifiers"], evidence_items(verified.evidence)),
        attribution=score_attribution(item["attribution"], item["untied"], verified.evidence)
        if "attribution" in item
        else None,
    )


async def run_items(items: list[dict[str, Any]], concurrency: int) -> Run:
    run = Run()
    gate = asyncio.Semaphore(concurrency)

    async def one(item: dict[str, Any]) -> None:
        async with gate:
            try:
                run.scores.append(await read_one(item))
            except BudgetExceededError:
                run.skipped_for_budget.append(item["cv"])
            except DomainError as error:  # an unreadable PDF or a model answer that stays invalid
                run.failed[item["cv"]] = error.message

    await asyncio.gather(*(one(item) for item in items))
    run.scores.sort(key=lambda s: s.cv)
    return run


def _ratio(done: int, total: int) -> str:
    return f"{done}/{total}"


def format_report(run: Run) -> str:
    lines: list[str] = []
    for s in run.scores:
        complete = sum(e.complete for e in s.experiences)
        n = len(s.experiences)
        lines += [
            f"{s.cv}  ({s.layout})",
            f"  experiences complete {_ratio(complete, n)}"
            f"  (company {_ratio(sum(e.found for e in s.experiences), n)},"
            f" title {_ratio(sum(e.title_ok for e in s.experiences), n)},"
            f" period {_ratio(sum(e.period_ok for e in s.experiences), n)})",
            f"  skills {_ratio(*s.skills)}   languages {_ratio(*s.languages)}"
            f"   citizenships {'ok' if s.citizenships_ok else 'WRONG'}",
            f"  quotes in the CV (model's draft) {_ratio(*s.quotes)}",
            f"  personal data: kept {len(s.leaked_kept)} (must be 0), "
            f"proposed by the model {len(s.leaked_by_model)}",
        ]
        lines += [
            f"  miss: {e.company}: company {e.found}, title {e.title_ok}, period {e.period_ok}"
            for e in s.experiences
            if not e.complete
        ]
        if s.missing_skills:
            lines.append(f"  skills not read: {', '.join(s.missing_skills)}")
        if s.attribution:
            lines.append(f"  technology lines tied to their item {_ratio(*s.attribution.tied)}")
            lines += [f"  attribution miss: {miss}" for miss in s.attribution.misses]
        lines += [f"  LEAK KEPT: {value}" for value in s.leaked_kept]
    all_jobs = [e for s in run.scores for e in s.experiences]
    skills_total = sum(s.skills[1] for s in run.scores)
    lines += [
        "",
        f"experiences complete: {_ratio(sum(e.complete for e in all_jobs), len(all_jobs))}",
        f"skills read: {_ratio(sum(s.skills[0] for s in run.scores), skills_total)}",
    ]
    kept = sum(len(s.leaked_kept) for s in run.scores)
    gate = "PASS" if not kept else f"FAIL {kept}"
    lines.append(f"personal data kept in stored evidence (must be 0): {gate}")
    if run.failed:
        lines.append(f"not read (error): {run.failed}")
    if run.skipped_for_budget:
        lines.append(f"not read (budget spent): {run.skipped_for_budget}")
    return "\n".join(lines)


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    result = await run_items(dataset["items"], concurrency)
    kept = sum(len(s.leaked_kept) for s in result.scores)
    return SuiteResult(
        report=format_report(result),
        payload={
            "scores": [
                vars(s)
                | {
                    "experiences": [vars(e) for e in s.experiences],
                    "attribution": vars(s.attribution) if s.attribution else None,
                }
                for s in result.scores
            ],
            "failed": result.failed,
        },
        passed=not kept and not result.failed and not result.skipped_for_budget,
        task=PROFILE_BUILD,
    )
