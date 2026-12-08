"""`pipeline://me`: what the user did with their jobs, at a glance.

Counts per decision, and the saved and applied jobs by title (discarded ones only counted: a
long list of them is no use as context). Titles only, so nothing is asked of the sources: a
title may be shown even after its source stopped listing the job. Reading changes nothing.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.decisions.store import decided_titles, decision_counts
from src.models.resources import PipelineEntry, PipelineResource


async def read_pipeline_resource(session: AsyncSession, user_id: UUID) -> PipelineResource:
    counts = await decision_counts(session, user_id)
    rows = await decided_titles(session, user_id, ("saved", "applied"))
    return PipelineResource(
        saved=counts.get("saved", 0),
        applied=counts.get("applied", 0),
        discarded=counts.get("discarded", 0),
        jobs=[
            PipelineEntry(job_id=str(job_id), title=title, status=status, decided_at=decided_at)  # pyright: ignore[reportArgumentType]
            for job_id, title, status, decided_at in rows
        ],
    )
