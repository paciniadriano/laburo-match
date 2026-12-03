"""Async engine and session factory.

The engine is the connection pool: one per process, created at startup. A session is one short
conversation with the database. Rule of the project: one session per concurrent task, never
shared inside `asyncio.gather`.
"""

from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def make_engine(url: str, **kwargs: Any) -> AsyncEngine:
    """Create the pool. `pool_pre_ping` replaces a connection the server closed while idle."""
    return create_async_engine(url, pool_pre_ping=True, **kwargs)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: after a commit, attributes stay readable. Otherwise the next read
    # would try to reload them lazily, which cannot happen outside an `await` in async code.
    return async_sessionmaker(engine, expire_on_commit=False)


async def release_connection(session: AsyncSession) -> None:
    """Give the session's connection back to the pool before waiting on something slow.

    A session keeps its connection until its transaction ends, and a model call takes seconds:
    held meanwhile, the connection is one fewer for every other worker and user, and Postgres
    keeps an idle transaction open for nothing. Ending the transaction returns it; the next
    statement takes one again. Objects already read stay usable (`expire_on_commit=False`).

    Only for a session that has written nothing yet: it commits whatever is pending, so the
    callers here read the cache, release, call the model, then write.
    """
    assert not (session.new or session.dirty or session.deleted), "unsaved changes"
    await session.commit()
