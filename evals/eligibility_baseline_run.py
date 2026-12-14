"""Run the eligibility baseline: the model alone decides, one call per posting and profile.

It reads what the product reads, in the same words: the posting text as served, then the
source's own fields as `ask_posting` shows them to its model ("[As listed on Get on Board]"),
then the candidate in prose. Its quotes are checked with the product's own matcher, so the
share found is comparable with the product's, where an unverified quote never reaches a card.
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from evals.eligibility_run import AREAS, PROFILES, EvalPosting, FixturePosting, load_posting
from evals.metrics.eligibility import Outcome
from src import llm
from src.app.jobs.qa import board_lines
from src.app.jobs.verify import quote_in
from src.config.data.locations import COUNTRIES
from src.core.errors import BudgetExceededError, LLMOutputError
from src.db.models import Job
from src.llm.backend import Usage
from src.llm.tasks import ELIGIBILITY_BASELINE
from src.models.eligibility_baseline import BaselineVerdict
from src.models.profile import Constraints
from src.models.profile_update import AreaRequest

_MODALITIES = {"remote": "remote", "hybrid": "hybrid", "onsite": "on-site"}


def source_lines(fields: FixturePosting | None) -> list[str]:
    """The source's fields in `ask_posting`'s words, plus the job's location as the source
    gives it ("Argentina"), which the product's code also reads; a bare "Remote" says nothing."""
    if fields is None:
        return []
    job = Job(
        modality=fields.modality,
        residence_text=fields.residence,
        office_text=fields.office_text,
        salary_text="",
    )
    lines = board_lines(job)
    if fields.location_text and fields.location_text != "Remote":
        lines.append(f"Location: {fields.location_text}")
    return lines


def _country(code: str) -> str:
    return COUNTRIES.get(code, (code,))[0]


def describe_candidate(constraints: Constraints, areas: list[AreaRequest]) -> str:
    """The profile as a person would state it; the office areas as the user asked for them."""
    names = [_MODALITIES[m] for m in constraints.accepted_modalities or []]
    lines = [
        f"Lives in: {_country(constraints.country or '')}",
        "Citizenships: " + ", ".join(map(_country, constraints.citizenships or [])),
        "Right to work besides citizenships: "
        + (", ".join(map(_country, constraints.work_authorizations or [])) or "none"),
        "Accepts: " + ", ".join(names) + " work",
    ]
    for area in areas:
        lines.append(f"Accepts an office within {area.radius_km} km of {area.place}")
    return "\n".join(lines)


def baseline_input(posting: EvalPosting, profile: str) -> str:
    parts = [posting.text]
    lines = source_lines(posting.fields)
    if lines and posting.fields is not None:
        parts.append(f"[As listed on {posting.fields.source}]\n" + "\n".join(lines))
    parts.append("[Candidate]\n" + describe_candidate(PROFILES[profile], AREAS.get(profile, [])))
    return "\n\n".join(parts)


def quotes_found(answer: BaselineVerdict, posting: EvalPosting) -> int:
    """Quotes that appear verbatim (whitespace aside) in the posting or the source's block."""
    lines = source_lines(posting.fields)
    return sum(
        1
        for quote in answer.quotes
        if quote_in(quote, posting.text) or any(quote_in(quote, line) for line in lines)
    )


@dataclass
class BaselineReport:
    outcomes: list[Outcome] = field(default_factory=list)  # one per item and profile: "01@AR"
    quotes: dict[str, tuple[int, int]] = field(default_factory=dict)  # "01@AR": (given, found)
    failed: dict[str, str] = field(default_factory=dict)  # "01@AR" -> why it got no verdict
    skipped_for_budget: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    paid_calls: int = 0  # calls that reached the provider; a cache hit reports no tokens


async def judge_items(items: list[dict[str, Any]], concurrency: int = 4) -> BaselineReport:
    report = BaselineReport()
    gate = asyncio.Semaphore(concurrency)

    async def one(item: dict[str, Any], posting: EvalPosting, profile: str, expected: str):
        name = f"{item['job']}@{profile}"
        async with gate:
            try:
                result = await llm.run(ELIGIBILITY_BASELINE.name, baseline_input(posting, profile))
            except BudgetExceededError:
                report.skipped_for_budget.append(name)
                return
            except LLMOutputError as error:
                report.failed[name] = error.message
                return
        answer = result.output
        assert isinstance(answer, BaselineVerdict)
        report.outcomes.append(Outcome(name, expected, answer.verdict, answer.reason))
        report.quotes[name] = (len(answer.quotes), quotes_found(answer, posting))
        report.usage += result.usage
        report.paid_calls += result.usage.input_tokens > 0

    calls = []
    for item in items:
        posting = load_posting(item)
        calls += [one(item, posting, p, expected) for p, expected in item["verdicts"].items()]
    await asyncio.gather(*calls)
    report.outcomes.sort(key=lambda o: o.job)
    report.skipped_for_budget.sort()
    return report
