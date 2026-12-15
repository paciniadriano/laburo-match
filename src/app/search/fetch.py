"""Ask every source for jobs, through the query index, and gather the answers."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.candidate import Candidate
from src.app.jobs.freshness import Cutoffs, unseen_cutoffs
from src.app.jobs.store import load_candidates, upsert_shared_jobs
from src.app.search.index import RequestPlan, indexed_job_ids, plan_requests, record_answers
from src.app.search.notes import not_asked_notes
from src.db.session import release_connection
from src.sources.base import JobSource, RequestAnswer, SourceJob, SourceQuery, SourceResult
from src.sources.registry import source_label

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fetched:
    jobs: list[SourceJob]
    warnings: list[str]
    by_source: dict[str, int]
    # Per source behind the index: what each asked request answered, and every request key of
    # this search (asked or not), whose jobs found so far still count.
    answered: dict[str, dict[str, RequestAnswer]] = field(default_factory=dict)
    keys: dict[str, list[str]] = field(default_factory=dict)
    # Sources whose jobs are shown only while recently confirmed: what the index may add.
    cutoffs: Cutoffs = field(default_factory=dict)
    # The roles a source asked less than daily was not asked for, with when it will be.
    notes: list[str] = field(default_factory=list)


async def _fetch(source: JobSource, query: SourceQuery, plan: RequestPlan) -> SourceResult:
    """A source is supposed to report problems as warnings; this catches the ones it did not.

    A source whose requests are all fresh is not called at all: that is what makes the index
    save money. One with no requests at all is still called, so it can say why (no market for
    the person's country, no role to search for).
    """
    if plan.fresh and not plan.due:
        return SourceResult([])
    try:
        return await source.fetch(query, plan.due)
    except Exception:
        logger.exception("source failed unexpectedly", extra={"source": source.name})
        return SourceResult([], ["unexpected error, skipped."])


async def fetch_all(
    session: AsyncSession, sources: list[JobSource], query: SourceQuery, now: datetime
) -> Fetched:
    # Reading the index uses the session, so it runs before the sources are asked in parallel:
    # a session must never be shared inside `asyncio.gather`. A source can take seconds, so its
    # connection goes back to the pool meanwhile, as during a model call; every caller has only
    # read so far, and what the sources say is written after.
    plans = [await plan_requests(session, source, query, now) for source in sources]
    await release_connection(session)
    results = await asyncio.gather(
        *(_fetch(source, query, plan) for source, plan in zip(sources, plans, strict=True))
    )
    indexed = [
        (source, plan, result)
        for source, plan, result in zip(sources, plans, results, strict=True)
        if source.refresh_days > 0
    ]
    return Fetched(
        jobs=[job for result in results for job in result.jobs],
        # Sources say what happened; one place says who, with the name people know.
        warnings=[
            f"{source_label(source.name)}: {warning}"
            for source, result in zip(sources, results, strict=True)
            for warning in result.warnings
        ],
        by_source={
            source.name: len(result.jobs) for source, result in zip(sources, results, strict=True)
        },
        answered={source.name: result.answered for source, _, result in indexed},
        keys={source.name: [*plan.fresh, *plan.due] for source, plan, _ in indexed},
        cutoffs=unseen_cutoffs(sources, now),
        notes=not_asked_notes(sources, plans, query),
    )


@dataclass(frozen=True)
class Gathered:
    candidates: list[Candidate]
    by_source: dict[str, int]


async def complete_from_index(
    session: AsyncSession, fetched: Fetched, stored: list[Candidate], now: datetime
) -> Gathered:
    """Record what the asked requests answered, then add every job the search's requests have
    found so far: the fresh ones were not asked, and an asked one may have answered only what
    is new. Called once the fetched jobs are stored, so the answers can link them.
    """
    for source, answered in fetched.answered.items():
        await record_answers(session, source, answered, now)
    stored_ids = {candidate.job_id for candidate in stored}
    by_source = dict(fetched.by_source)
    known: set[UUID] = set()
    for source, keys in fetched.keys.items():
        seen_after = fetched.cutoffs.get(source)
        found = await indexed_job_ids(session, source, keys, seen_after)
        only_indexed = found - stored_ids - known
        by_source[source] = by_source.get(source, 0) + len(only_indexed)
        known |= only_indexed
    return Gathered(stored + await load_candidates(session, known), by_source)


async def refresh_before_showing(
    session: AsyncSession, sources: list[JobSource], query: SourceQuery, now: datetime
) -> list[str]:
    """Ask the sources whose jobs must be confirmed to be shown for their due requests, and
    store what they say; returns their warnings.

    Run by every tool before it shows jobs. Nothing is asked when another search or user
    refreshed those requests recently: the index knows. A job the source no longer returns
    keeps its old `last_seen_at`, which is what keeps it from being shown.
    """
    confirming = [source for source in sources if source.max_unseen_hours > 0]
    if not confirming:
        return []
    fetched = await fetch_all(session, confirming, query, now)
    await upsert_shared_jobs(session, fetched.jobs, now)
    for source, answered in fetched.answered.items():
        await record_answers(session, source, answered, now)
    return fetched.warnings
