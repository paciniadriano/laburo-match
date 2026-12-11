"""One call at a time per draft, with no connection held while the model answers.

Taking the lease is one conditional UPDATE: it succeeds only when nobody holds the draft or the
holder's lease has expired. A call that cannot take it returns at once and the host calls
again; nothing waits or queues. The holder frees it when it ends, also when it is cancelled. A
process that dies frees nothing, and its lease simply expires: the next call takes it and
resumes the workflow from its checkpoint.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from uuid import UUID

import anyio
from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.config.constants import DRAFT_LEASE_SECONDS
from src.db.models import Draft


async def take_lease(session: AsyncSession, draft_id: UUID, now: datetime) -> bool:
    """True when this call now holds the draft; False when a live call already does."""
    taken = await session.scalar(
        update(Draft)
        .where(Draft.id == draft_id, or_(Draft.lease_until.is_(None), Draft.lease_until < now))
        .values(lease_until=now + timedelta(seconds=DRAFT_LEASE_SECONDS))
        .returning(Draft.id)
    )
    return taken is not None


async def release_lease(session: AsyncSession, draft_id: UUID) -> None:
    await session.execute(update(Draft).where(Draft.id == draft_id).values(lease_until=None))


@asynccontextmanager
async def draft_lease(
    sessions: async_sessionmaker[AsyncSession], draft_id: UUID, now: datetime
) -> AsyncIterator[bool]:
    """Yields whether this call holds the draft. Each step uses its own short session, so no
    connection stays open while the workflow runs.

    The release is shielded: FastMCP cancels a call through an anyio scope, where every await
    in the cancelled scope raises again, so an unshielded release would never run.
    """
    async with sessions() as session:
        taken = await take_lease(session, draft_id, now)
        await session.commit()
    if not taken:
        yield False
        return
    try:
        yield True
    finally:
        with anyio.CancelScope(shield=True):
            async with sessions() as session:
                await release_lease(session, draft_id)
                await session.commit()
