"""May this user see this job right now? Every tool that shows one job asks here first.

Two rules. A job from a source is shared and anyone may see it; one a user pasted is private,
and anyone else is told it does not exist. And a job whose source requires confirming what is
shown (Get on Board's terms: refreshed every 24 h, removed within 24 h of it disappearing) is
shown only while the source still lists it.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.freshness import still_listed, unseen_cutoffs
from src.app.search.fetch import refresh_before_showing
from src.core.errors import JobNoLongerListedError, JobNotFoundError
from src.db.models import Job
from src.sources.base import JobSource, SourceQuery


async def visible_job(session: AsyncSession, user_id: UUID, job_id: str) -> Job:
    """A job from a source or one this user pasted. Anything else, and an id that is not a UUID
    (a card position, say), is reported as not found: someone else's pasted job is private,
    and its existence is not the caller's business."""
    try:
        parsed = UUID(job_id)
    except ValueError:
        raise JobNotFoundError() from None
    job = await session.get(Job, parsed)
    if job is None or job.owner_user_id not in (None, user_id):
        raise JobNotFoundError()
    return job


async def job_to_show(
    session: AsyncSession,
    sources: list[JobSource],
    query: SourceQuery,
    user_id: UUID,
    job_id: str,
    now: datetime,
) -> Job:
    """The job, once its source has confirmed it is still listed. The caller commits: the
    refresh stores what the source said. Asks nothing when a search refreshed it recently."""
    job = await visible_job(session, user_id, job_id)
    await refresh_before_showing(session, sources, query, now)
    await session.flush()
    await session.refresh(job)  # the refresh may have moved its `last_seen_at`
    if not still_listed(job.source, job.last_seen_at, unseen_cutoffs(sources, now)):
        raise JobNoLongerListedError()
    return job
