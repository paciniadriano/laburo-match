"""What every MCP tool needs from the running server, and how a call gets its user and session."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from fastmcp import Context
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.cv.intake import StoredCv
from src.app.profile.store import ensure_user, find_user_id, subject_of
from src.config.settings import Settings
from src.core.errors import CvUploadLimitError, LoginRequiredError
from src.core.security import LOCAL_SUBJECT, current_email, current_subject, user_hash
from src.core.spending import Payer, pay_as, take_daily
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
    if state.settings.app_env != "production":
        return subject or LOCAL_SUBJECT
    if subject is None:
        raise LoginRequiredError()
    pay_as(payer_for(state, subject))
    return subject


async def pay_for_upload(state: AppState, session: AsyncSession, stored: StoredCv) -> None:
    """The upload page has no MCP token: its signed link names the user. In production the
    reading is charged to them, and a new CV counts against their daily uploads (the same PDF
    again does not); past the limit nothing is stored, since the caller has not committed."""
    if state.settings.app_env != "production":
        return
    pay_as(payer_for(state, await subject_of(session, stored.user_id)))
    limit = state.settings.user_daily_cv_uploads
    if not stored.unchanged and not await take_daily("cv_uploads", limit):
        raise CvUploadLimitError(limit)


def payer_for(state: AppState, subject: str) -> Payer:
    """In production every request spends for its user, within their daily limits."""
    settings = state.settings
    return Payer(
        sessions=state.sessions,
        user_key=user_hash(subject, settings.upload_signing_secret.get_secret_value()),
        user_daily_usd=settings.user_daily_cost_usd,
        daily_ceiling_usd=settings.daily_cost_ceiling_usd,
    )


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
        production = state.settings.app_env == "production"
        max_users = state.settings.max_users if production else None
        user_id = await (
            ensure_user(session, subject, max_users, current_email())
            if create_user
            else find_user_id(session, subject)
        )
        yield session, user_id
        await session.commit()
