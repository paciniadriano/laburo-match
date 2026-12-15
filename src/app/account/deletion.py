"""Everything a user stored, counted and deleted.

Every private table hangs from `users` with ON DELETE CASCADE (profile, evidence, CVs, runs
and their verdicts, decisions, drafts, atom links, pending changes, and the postings they
pasted, which take their extractions with them), so one DELETE removes it all in one
transaction. The draft workflow's LangGraph threads have no foreign key: the caller deletes
them first, by the ids this module gives. Shared jobs belong to no one and stay; usage counters
name a hash, not a person, and stay so that deleting an account never resets its day.
"""

from uuid import UUID

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.drafting.run import thread_id
from src.db.models import CvFile, Decision, Draft, Evidence, Job, SearchRun, User


async def stored_counts(session: AsyncSession, user_id: UUID) -> dict[str, int]:
    """What the user would lose, in words a person reads."""
    queries: dict[str, Select[int]] = {
        "profile items": select(func.count())
        .select_from(Evidence)
        .where(Evidence.user_id == user_id, Evidence.active),
        "CVs": select(func.count()).select_from(CvFile).where(CvFile.user_id == user_id),
        "searches": select(func.count())
        .select_from(SearchRun)
        .where(SearchRun.user_id == user_id, SearchRun.kind == "search"),
        "pasted postings": select(func.count())
        .select_from(Job)
        .where(Job.owner_user_id == user_id),
        "saved, discarded or applied jobs": select(func.count())
        .select_from(Decision)
        .where(Decision.user_id == user_id),
        "letters": select(func.count()).select_from(Draft).where(Draft.user_id == user_id),
    }
    return {name: (await session.scalar(query)) or 0 for name, query in queries.items()}


async def draft_threads(session: AsyncSession, user_id: UUID) -> list[str]:
    """Every LangGraph thread the user's drafts may have left: one per version. A finished or
    failed version already deleted its own, so most of these no longer exist."""
    drafts = (
        await session.execute(select(Draft.id, Draft.version).where(Draft.user_id == user_id))
    ).all()
    return [thread_id(draft_id, v) for draft_id, version in drafts for v in range(1, version + 1)]


async def delete_user(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(delete(User).where(User.id == user_id))
