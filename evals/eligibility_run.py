"""Run the eligibility eval: the same path as `search_jobs` + `screen_batch`.

Source fields -> prefilter (code; a discard ends there, with no LLM call) -> posting text ->
`job_extraction` (LLM) -> quote verification -> where the job is (GeoNames, in the dev
database: run `make migrate` first) -> eligibility verdict (code). The facts are cached in the
LLM layer (see `llm/eval_cache.py`), not in Postgres; nothing is written to the database.

Each item is judged for one or more profiles (`verdicts`: {"AR": ..., "BR": ...}), from one
extraction, as in production: the facts belong to the job, the comparison to the user. An item
is a spike fixture or a pasted text (`fixture`), or a Google Jobs recording plus the posting's
`external_id`.
"""

import ast
import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evals.metrics.eligibility import Outcome
from src import llm
from src.app.eligibility.declared import Declared
from src.app.eligibility.job_places import locate_job
from src.app.eligibility.rules import evaluate_eligibility
from src.app.jobs.candidate import Candidate
from src.app.jobs.pasted import clean_pasted_text
from src.app.jobs.verify import verify_facts
from src.app.profile.areas import resolve_office_areas
from src.app.search.prefilter import prefilter_reason
from src.config.constants import JOB_TEXT_MAX_CHARS
from src.core import clock
from src.core.errors import BudgetExceededError, LLMOutputError
from src.core.text import visible_text
from src.llm.backend import Usage
from src.llm.tasks import JOB_EXTRACTION
from src.models.job_facts import JobFacts
from src.models.profile import Constraints
from src.models.profile_update import AreaRequest
from src.sources import getonbrd, google_jobs
from src.sources.base import SourceModality
from src.sources.getonbrd import declared_residence, normalize_modality

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASETS = REPO_ROOT / "evals" / "datasets"

# The dataset's "reference_profile" is prose; this is the same person as data. Remote only,
# like the seeded sample profile.
REFERENCE_CONSTRAINTS = Constraints(
    country="AR",
    citizenships=["AR"],
    work_authorizations=["AR"],
    accepted_modalities=["remote"],
)
# Profile independence: the same postings judged for someone in Brazil, so a verdict that does
# not change with the user (or changes the wrong way) shows up.
PROFILES: dict[str, Constraints] = {
    "AR": REFERENCE_CONSTRAINTS,
    "BR": Constraints(
        country="BR",
        citizenships=["BR"],
        work_authorizations=["BR"],
        accepted_modalities=["remote"],
    ),
    # Citizenship is not residence: the AR person with an Italian passport too. It meets a
    # requirement of EU citizenship, never one of living in the EU.
    "AR-EU": Constraints(
        country="AR",
        citizenships=["AR", "IT"],
        work_authorizations=["AR"],
        accepted_modalities=["remote"],
    ),
    # Office work: someone in Palermo (Buenos Aires) and someone in Las Condes (Santiago), who
    # go to an office up to 10 km away. Their areas are resolved at run time, as `update_profile`
    # resolves them (`AREAS`).
    "AR-H": Constraints(
        country="AR",
        citizenships=["AR"],
        work_authorizations=["AR"],
        accepted_modalities=["remote", "hybrid", "onsite"],
    ),
    "CL-H": Constraints(
        country="CL",
        citizenships=["CL"],
        work_authorizations=["CL"],
        accepted_modalities=["remote", "hybrid", "onsite"],
    ),
}
PREFILTERED = "Discarded by the search prefilter"

AREAS: dict[str, list[AreaRequest]] = {
    "AR-H": [AreaRequest(place="Palermo, Buenos Aires", radius_km=10)],
    "CL-H": [AreaRequest(place="Las Condes", radius_km=10)],
}


async def with_areas(
    sessions: async_sessionmaker[AsyncSession], profiles: dict[str, Constraints]
) -> dict[str, Constraints]:
    """The profiles with their office areas resolved against GeoNames."""
    resolved = dict(profiles)
    async with sessions() as session:
        for name, requests in AREAS.items():
            base = profiles[name]
            check = await resolve_office_areas(session, requests, base.country or "", 30)
            if check.not_applied:
                raise ValueError(f"profile {name}: {check.not_applied}")
            resolved[name] = base.model_copy(update={"office_areas": check.areas})
    return resolved


@dataclass
class RunReport:
    outcomes: list[Outcome] = field(default_factory=list)  # one per item and profile: "01@AR"
    failed: dict[str, str] = field(default_factory=dict)  # item -> why it could not be judged
    skipped_for_budget: list[str] = field(default_factory=list)  # items
    prefiltered: list[str] = field(default_factory=list)  # "01@AR": discarded before any LLM call
    usage: Usage = field(default_factory=Usage)
    paid_calls: int = 0  # extractions that reached the provider; a cache hit reports no tokens


def load_dataset(dataset: str, split: str) -> dict[str, Any]:
    return json.loads((DATASETS / split / f"{dataset}.json").read_text())


@dataclass(frozen=True)
class FixturePosting:
    title: str
    body: str
    modality: SourceModality  # what the source declared, as the adapter would store it
    location_text: str  # the source's countries, as the adapter would store them
    residence: str  # who may apply to a remote job, as the adapter would store it
    source: str = "Get on Board"  # the label the evidence names
    office_text: str = ""  # the office cities the source declares, as the adapter stores them


def parse_fixture(fixture: str) -> FixturePosting | None:
    """Split a spike fixture into the posting text and the source's own fields.

    The header (job number, `title:`, a line of aggregator metadata) is not posting text: the
    server never shows it to the model. Its modality, countries and office cities (`cities=`,
    "City, Country" as the adapter expands them) are what the adapter stores as structured
    fields, and they reach the prefilter and eligibility, as in production. None when the file
    has no such header.
    """
    lines = fixture.splitlines()
    title, meta, body_start = "", "", 0
    for index, line in enumerate(lines[:4]):
        if line.startswith("title: "):
            title = line.removeprefix("title: ")
        elif line.startswith("aggregator fields:"):
            meta, body_start = line, index + 1
    if not title or not body_start:
        return None
    modality = re.search(r"remote_modality=(\S+)", meta)
    countries = re.search(r"countries=(\[.*?\])", meta)
    names = ast.literal_eval(countries.group(1)) if countries else []
    cities = re.search(r"cities=(\[.*?\])", meta)
    declared_modality = modality.group(1) if modality else None
    return FixturePosting(
        title=title,
        body="\n".join(lines[body_start:]).strip(),
        modality=normalize_modality(declared_modality),
        location_text=", ".join(names),
        # The spike fixtures predate the expanded `location_tenants`, so a "locally remote" job
        # has no list here, as an old recording would have none.
        residence=declared_residence({"remote_modality": declared_modality}),
        office_text="; ".join(ast.literal_eval(cities.group(1))) if cities else "",
    )


def posting_text_as_served(fixture: str) -> str:
    """The text the server would show the model: `title`, newline, body. A file without the
    spike header is a posting the user pasted, so it is cleaned as `analyze_posting` cleans it
    (invisible characters removed among others); a recorded one loses only its invisible
    characters, as every source's text does."""
    posting = parse_fixture(fixture)
    if posting is None:
        return clean_pasted_text(fixture)
    return visible_text(f"{posting.title}\n{posting.body}")  # as `SourceJob` keeps a source's


def prefiltered_reason(posting: FixturePosting | None, constraints: Constraints) -> str | None:
    """The search prefilter on the source's fields. The age checks do not apply: a fixture has
    no date, and a job without a date is always kept."""
    if posting is None:
        return None
    candidate = Candidate(
        uuid4(), posting.title, None, posting.modality, posting.location_text, posting.body,
        "", posting.residence,
    )  # fmt: skip
    return prefilter_reason(candidate, clock.now(), max_age_days=30, country=constraints.country)


def _declared(posting: FixturePosting | None) -> Declared | None:
    """The source fields as the screening step reads them from the `jobs` row."""
    if posting is None or posting.modality == "unknown":
        return None
    offices = posting.location_text if posting.modality in ("hybrid", "onsite") else ""
    return Declared(posting.source, posting.modality, offices, posting.residence)


@dataclass(frozen=True)
class EvalPosting:
    text: str  # what the model reads, capped as in production
    fields: FixturePosting | None  # the source's own fields; None for a pasted text


def _google_posting(path: Path, external_id: str) -> EvalPosting:
    """A recorded Google Jobs posting, parsed by the adapter as a search would store it."""
    jobs, _ = google_jobs.read_answer(json.loads(path.read_text()))
    job = next(job for job in jobs if job.external_id == external_id)
    fields = FixturePosting(
        job.title, job.body, job.modality, job.location_text, job.residence_text, "Google Jobs"
    )
    return EvalPosting(f"{job.title}\n{job.body}"[:JOB_TEXT_MAX_CHARS], fields)


def _getonbrd_posting(path: Path, external_id: str) -> EvalPosting:
    """A recorded Get on Board job, parsed by the adapter as a search would store it."""
    items = json.loads(path.read_text())["data"]
    job = next(j for j in map(getonbrd.parse_job, items) if j and j.external_id == external_id)
    fields = FixturePosting(
        job.title,
        job.body,
        job.modality,
        job.location_text,
        job.residence_text,
        "Get on Board",
        job.office_text,
    )
    return EvalPosting(f"{job.title}\n{job.body}"[:JOB_TEXT_MAX_CHARS], fields)


def load_posting(item: dict[str, Any]) -> EvalPosting:
    """A translated item (`text`) keeps its original's source fields and only reads another
    text, so the language is the one thing that differs between the two."""
    posting = _load_original(item)
    if "text" not in item:
        return posting
    text = posting_text_as_served((REPO_ROOT / item["text"]).read_text())
    return EvalPosting(text[:JOB_TEXT_MAX_CHARS], posting.fields)


def _load_original(item: dict[str, Any]) -> EvalPosting:
    path = REPO_ROOT / item["fixture"]
    if "external_id" in item and "getonbrd" in item["fixture"]:
        return _getonbrd_posting(path, item["external_id"])
    if "external_id" in item:
        return _google_posting(path, item["external_id"])
    fixture = path.read_text()
    return EvalPosting(posting_text_as_served(fixture)[:JOB_TEXT_MAX_CHARS], parse_fixture(fixture))


async def classify(
    item: dict[str, Any],
    sessions: async_sessionmaker[AsyncSession] | None,
    profiles: dict[str, Constraints] = PROFILES,
) -> tuple[list[Outcome], Usage]:
    """Every profile of one item. The prefilter depends on the profile, so it runs for each;
    the extraction runs once, only if some profile still needs it."""
    posting = load_posting(item)
    outcomes: list[Outcome] = []
    pending: list[tuple[str, str, Constraints]] = []
    for profile, expected in item["verdicts"].items():
        name, constraints = f"{item['job']}@{profile}", profiles[profile]
        reason = prefiltered_reason(posting.fields, constraints)
        if reason:
            message = f"{PREFILTERED} ({reason}), before any LLM call."
            outcomes.append(Outcome(name, expected, "not_eligible", message))
        else:
            pending.append((name, expected, constraints))
    if not pending:
        return outcomes, Usage()
    result = await llm.run(JOB_EXTRACTION.name, posting.text)
    assert isinstance(result.output, JobFacts)
    facts = verify_facts(result.output, posting.text).facts  # made-up quotes are dropped
    fields = posting.fields
    located = None
    if sessions is not None:  # tests of the runner itself have no database
        async with sessions() as session:
            located = await locate_job(
                session,
                facts,
                posting.text,
                fields.office_text if fields else "",
                fields.location_text if fields else "",
                fields.modality if fields else "unknown",
            )
    for name, expected, constraints in pending:
        verdict = evaluate_eligibility(facts, constraints, _declared(fields), located)
        outcomes.append(Outcome(name, expected, verdict.verdict, verdict.reason))
    return outcomes, result.usage


async def run_items(
    items: list[dict[str, Any]],
    concurrency: int = 4,
    sessions: async_sessionmaker[AsyncSession] | None = None,
) -> RunReport:
    """`sessions` reach the database where GeoNames is loaded; None skips locating jobs."""
    report = RunReport()
    gate = asyncio.Semaphore(concurrency)
    profiles = await with_areas(sessions, PROFILES) if sessions is not None else PROFILES

    async def one(item: dict[str, Any]) -> None:
        async with gate:
            try:
                outcomes, usage = await classify(item, sessions, profiles)
            except BudgetExceededError:
                report.skipped_for_budget.append(item["job"])
            except LLMOutputError as error:
                report.failed[item["job"]] = error.message
            else:
                report.outcomes.extend(outcomes)
                report.usage += usage
                report.paid_calls += usage.input_tokens > 0
                report.prefiltered += [o.job for o in outcomes if o.reason.startswith(PREFILTERED)]

    await asyncio.gather(*(one(item) for item in items))
    report.outcomes.sort(key=lambda o: o.job)
    report.prefiltered.sort()
    return report
