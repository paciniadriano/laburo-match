"""The matching eval: hand-written requirements through the product's split, linking and levels.

Requirements come from the dataset, not from extraction, so labels can be written before any
run and the eval measures matching alone (extraction has its own eval). The evidence is the
sample profile built by the seed's own function, and `today` is the date its labels assume.

Each run asks the model again in its own cache round: the runs are independent calls, which is
what stability needs, and a rerun of the eval replays them for free.
"""

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from evals.eligibility_run import REPO_ROOT
from evals.metrics.matching import Outcome, format_report, item_scores, score
from evals.result import SuiteResult
from src.app.matching.atom_links import ask_links
from src.app.matching.linking import evidence_block, linkable_evidence
from src.app.matching.match import level_requirements
from src.app.matching.split import ask_split, atom_key, requirement_key, requirements_to_split
from src.app.profile.seed import sample_evidence_row
from src.db.models import Evidence
from src.llm.eval_cache import cache_round
from src.llm.tasks import REQUIREMENT_LINKING
from src.models.atom_linking import EvidenceLink
from src.models.job_facts import Requirement
from src.models.requirement_split import AtomGroup

RUNS = 3
# The dataset names languages in English; requirements carry ISO 639-1 codes.
LANGUAGE_CODES = {"spanish": "es", "english": "en", "portuguese": "pt"}


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    sample = json.loads((REPO_ROOT / dataset["profile_evidence"]).read_text())
    evidence = sample_evidence(sample)
    today = date.fromisoformat(sample["as_of"])
    jobs = jobs_of(dataset["items"])

    runs: list[dict[str, Outcome]] = []
    for number in range(RUNS):
        with cache_round(number):
            runs.append(await one_run(jobs, evidence, today, concurrency))

    conflicts = dataset.get("excluded_from_thresholds", [])
    scores = score(dataset["items"], runs, conflicts)
    return SuiteResult(
        report=format_report(scores, dataset["items"], runs),
        payload={
            "false_met": scores.false_met,
            "asked_false_met": scores.asked_false_met,
            "rest_false_met": scores.rest_false_met,
            "rest_judgements": scores.rest_judgements,
            "correct": scores.correct,
            "measured": len(scores.measured),
            "same_level": scores.same_level,
            "same_split": scores.same_split,
            "linked": len(scores.linked),
            "related_expected": scores.related_expected,
            "related_found": scores.related_found,
            "related_extra": scores.related_extra,
            "runs": [
                {key: outcome.level for key, outcome in outcomes.items()} for outcomes in runs
            ],
        },
        passed=scores.passed,
        task=REQUIREMENT_LINKING,
        items=item_scores(dataset["items"], runs, conflicts),
    )


def sample_evidence(sample: dict[str, Any]) -> list[Evidence]:
    """The sample profile as evidence rows, exactly as the seed stores them."""
    rows = [sample_evidence_row(None, None, item) for item in sample["evidence"]]
    return [
        Evidence(**{k: v for k, v in row.items() if k not in ("user_id", "cv_file_id")})
        for row in rows
    ]


@dataclass(frozen=True)
class DatasetJob:
    keys: list[str]  # dataset keys, in the order of `requirements`
    requirements: list[Requirement]


def jobs_of(items: list[dict[str, Any]]) -> dict[str, DatasetJob]:
    """The dataset's requirements grouped by job, in the dataset's order."""
    jobs: dict[str, DatasetJob] = {}
    for item in items:
        job = jobs.setdefault(item["job"], DatasetJob([], []))
        job.keys.append(item["key"])
        job.requirements.append(to_requirement(item))
    return jobs


def to_requirement(item: dict[str, Any]) -> Requirement:
    """A dataset item as the extraction would have written it."""
    return Requirement(
        text=item["text"],
        quote="",
        type=item["type"],
        required=item["required"],
        min_years=item.get("min_years") or 0,
        qualifier="",
        language=LANGUAGE_CODES.get(item.get("language") or "", ""),
        cefr=item.get("cefr") or "",
        education_level=item.get("education_rank") or "",
        equivalent_experience_ok=bool(item.get("equivalent_experience_ok")),
    )


async def one_run(
    jobs: dict[str, DatasetJob], evidence: list[Evidence], today: date, concurrency: int
) -> dict[str, Outcome]:
    """Split every job, link every distinct atom once (as the per-user cache would), level."""
    groups, links = await split_and_link(jobs, evidence, concurrency)

    outcomes: dict[str, Outcome] = {}
    for name, job in jobs.items():
        levels = level_requirements(job.requirements, groups[name], links, evidence, today)
        for index, (key, level) in enumerate(zip(job.keys, levels, strict=True)):
            group = groups[name].get(requirement_key(index))
            scored = level.level if level.level != "not_assessable" else None
            outcomes[key] = _outcome(scored, group, links)
    return outcomes


async def split_and_link(
    jobs: dict[str, DatasetJob], evidence: list[Evidence], concurrency: int
) -> tuple[dict[str, dict[str, AtomGroup]], dict[str, list[EvidenceLink]]]:
    """The product's split of every job and links of every distinct atom (asked once, as the
    per-user cache would): what `level_requirements` reads. Also used by the drafts eval."""
    limit = asyncio.Semaphore(concurrency)

    async def split(job: DatasetJob) -> dict[str, AtomGroup]:
        to_split = requirements_to_split(job.requirements)
        if not to_split:
            return {}
        async with limit:
            verified, _, _ = await ask_split(to_split)
        return verified.groups

    groups = dict(
        zip(jobs, await asyncio.gather(*(split(job) for job in jobs.values())), strict=True)
    )

    atoms: dict[str, str] = {}
    for job_groups in groups.values():
        for group in job_groups.values():
            for atom in group.atoms:
                atoms.setdefault(atom_key(atom), atom)
    items = linkable_evidence(evidence)
    asked = await ask_links(evidence_block(items), list(atoms.values()), {i.label for i in items})
    return groups, {key: asked.links.get(index, []) for index, key in enumerate(atoms)}


def _outcome(
    level: str | None, group: AtomGroup | None, links: dict[str, list[EvidenceLink]]
) -> Outcome:
    if group is None:
        return Outcome(level)
    per_atom = [(atom, links.get(atom_key(atom), [])) for atom in group.atoms]
    return Outcome(
        level,
        combinator=group.combinator,
        atoms=frozenset(atom_key(atom) for atom in group.atoms),
        direct=_labels(per_atom, "direct"),
        related=_labels(per_atom, "related"),
        shown=f"{group.combinator}: " + "; ".join(_shown(atom, found) for atom, found in per_atom),
    )


def _shown(atom: str, found: list[EvidenceLink]) -> str:
    """`React E5/dir,E15/rel` for the report."""
    links = ",".join(f"{link.evidence_id}/{link.relation[:3]}" for link in found)
    return f"{atom[:28]} {links or '-'}"


def _labels(per_atom: Sequence[tuple[str, list[EvidenceLink]]], relation: str) -> frozenset[str]:
    return frozenset(
        link.evidence_id for _, found in per_atom for link in found if link.relation == relation
    )
