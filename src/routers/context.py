"""What every MCP tool needs from the running server, and how a call gets its user and session."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from fastmcp import Context
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.store import ensure_user, find_user_id
from src.config.settings import Settings
from src.core.errors import LoginRequiredError
from src.core.security import LOCAL_SUBJECT, current_subject
from src.sources.base import JobSource


@dataclass(frozen=True)
class AppState:
    """Process-wide objects created at startup. Clients of a pool, never per-request state."""

    sessions: async_sessionmaker[AsyncSession]
    settings: Settings
    sources: list[JobSource]
    checkpointer: AsyncPostgresSaver  # the draft workflow's, on its own small pool


def app_state(ctx: Context) -> AppState:
    return ctx.lifespan_context["app"]


def caller_subject(state: AppState) -> str:
    """Who is calling: the token's user, or the local user when the server has no auth.
    Production never falls back to the local user (fail closed)."""
    subject = current_subject()
    if subject is not None:
        return subject
    if state.settings.app_env == "production":
        raise LoginRequiredError()
    return LOCAL_SUBJECT


async def current_user_id(state: AppState) -> UUID:
    """The caller's user id. It comes from the auth context, never from a tool argument."""
    subject = caller_subject(state)
    async with state.sessions() as session:
        return await find_user_id(session, subject)


@asynccontextmanager
async def user_session(
    state: AppState, create_user: bool = False
) -> AsyncIterator[tuple[AsyncSession, UUID]]:
    """One session and the caller's user id, committed if the block ends without an error.

    `create_user` is for the tool a new user starts with (`build_profile`); every other tool
    needs an existing account and fails with PROFILE_REQUIRED without one.
    """
    async with state.sessions() as session:
        subject = caller_subject(state)
        user_id = await (
            ensure_user(session, subject) if create_user else find_user_id(session, subject)
        )
        yield session, user_id
        await session.commit()
