"""The LangGraph checkpointer of the draft workflow: its tables and its connections.

LangGraph creates and migrates its own tables (`setup()`), so Alembic ignores them; startup runs
`setup()` under the migration lock. The server keeps a small pool of its own, because the saver
needs autocommit connections, which the SQLAlchemy pool does not give.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.engine import make_url

from src.config.constants import CHECKPOINTER_POOL_SIZE

# Created and migrated by `setup()`, never by Alembic (its autogenerate skips them).
CHECKPOINTER_TABLES = frozenset(
    {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
)


def psycopg_url(url: str) -> str:
    """psycopg does not understand SQLAlchemy's `postgresql+psycopg://` driver suffix."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def setup_checkpointer(url: str) -> None:
    """Create or migrate the checkpointer's tables; a no-op when they are up to date."""
    with PostgresSaver.from_conn_string(psycopg_url(url)) as saver:
        saver.setup()


@asynccontextmanager
async def open_checkpointer(url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """The saver on a pool that opens a connection only when a draft runs (`min_size=0`)."""
    pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
        psycopg_url(url),
        min_size=0,
        max_size=CHECKPOINTER_POOL_SIZE,
        # What LangGraph's saver requires of its connections.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=False,
    )
    await pool.open()
    try:
        yield AsyncPostgresSaver(pool)  # pyright: ignore[reportArgumentType]
    finally:
        await pool.close()
