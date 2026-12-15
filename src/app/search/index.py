"""The query index: ask a source only for the requests that are due, and know the rest.

A source with `refresh_days > 0` is asked a request at most that often. In between, the jobs
that request found last time are read from the database, so a second search (or another user's)
spends nothing. Sources with `refresh_days == 0` (free sources and every replay) never read or
write here: they are asked every time, and a demo stays offline from shared state.

Request keys and states come from the adapter and are stored without being read.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Uuid, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Job, SourceRequest, SourceRequestJob
from src.sources.base import JobSource, RequestAnswer, SourceQuery, SourceState


@dataclass(frozen=True)
class RequestPlan:
    due: dict[str, SourceState | None]  # to ask, each with its previous state
    fresh: list[str]  # answered recently enough: read from the index instead
    # When each fresh key was last answered: what the search tells the person about the keys it
    # did not ask (`app/search/notes.py`).
    last_asked: dict[str, datetime] = field(default_factory=dict)


async def plan_requests(
    session: AsyncSession, source: JobSource, query: SourceQuery, now: datetime
) -> RequestPlan:
    """Split the source's requests into those to ask now and those the index still answers."""
    keys = list(dict.fromkeys(source.request_keys(query)))
    if source.refresh_days <= 0:
        return RequestPlan({key: None for key in keys}, [])
    rows = await session.execute(
        select(SourceRequest.request_key, SourceRequest.last_fetched_at, SourceRequest.state).where(
            SourceRequest.source == source.name, SourceRequest.request_key.in_(keys)
        )
    )
    known = {row.request_key: row for row in rows}
    fresh_after = now - timedelta(days=source.refresh_days)
    due: dict[str, SourceState | None] = {}
    fresh: list[str] = []
    last_asked: dict[str, datetime] = {}
    for key in keys:
        row = known.get(key)
        if row is not None and row.last_fetched_at > fresh_after:
            fresh.append(key)
            last_asked[key] = row.last_fetched_at
        else:
            due[key] = row.state if row is not None else None
    return RequestPlan(due, fresh, last_asked)


async def record_answers(
    session: AsyncSession, source: str, answered: Mapping[str, RequestAnswer], now: datetime
) -> None:
    """Mark each answered request fresh, keep its new state and link the jobs it returned.

    Runs after the jobs are stored, so every external id it links already has a row. A job
    the request found before stays linked: an incremental answer only brings what is new.
    """
    for key, answer in answered.items():
        upsert = insert(SourceRequest).values(
            id=uuid4(), source=source, request_key=key, last_fetched_at=now, state=answer.state
        )
        upsert = upsert.on_conflict_do_update(
            index_elements=["source", "request_key"],
            set_={"last_fetched_at": now, "state": answer.state},
        ).returning(SourceRequest.id)
        request_id = (await session.execute(upsert)).scalar_one()
        if not answer.external_ids:
            continue
        found = select(
            literal(request_id, Uuid()), Job.id, literal(now, DateTime(timezone=True))
        ).where(
            Job.owner_user_id.is_(None),
            Job.source == source,
            Job.external_id.in_(answer.external_ids),
        )
        await session.execute(
            insert(SourceRequestJob)
            .from_select(["request_id", "job_id", "first_seen_at"], found)
            .on_conflict_do_nothing()
        )


async def indexed_job_ids(
    session: AsyncSession, source: str, keys: list[str], seen_after: datetime | None = None
) -> set[UUID]:
    """Every job the given requests have found so far; with `seen_after`, only those the source
    returned since then (a source whose jobs must be confirmed to be shown)."""
    if not keys:
        return set()
    query = (
        select(SourceRequestJob.job_id)
        .join(SourceRequest, SourceRequest.id == SourceRequestJob.request_id)
        .where(SourceRequest.source == source, SourceRequest.request_key.in_(keys))
        .distinct()
    )
    if seen_after is not None:
        query = query.join(Job, Job.id == SourceRequestJob.job_id).where(
            Job.last_seen_at >= seen_after
        )
    return set(await session.scalars(query))
