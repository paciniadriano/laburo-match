"""Search runs: what a user has already seen, and creating a run with its queue of jobs."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, delete, exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.search.plan import SearchPlan
from src.app.search.selection import Selection
from src.config.constants import RUN_TTL_HOURS
from src.core.errors import RunExpiredError, RunNotFoundError
from src.db.models import Decision, RunJob, SearchRun


def _unfinished(stale_before: datetime) -> ColumnElement[bool]:
    """Rows without a verdict that a new search takes over: `pending`, `processing` by a call
    that died, or `failed`. A job fails after two attempts, which usually means the provider
    was down: retried by the next search, a daily user does not lose it for good, and a job
    that always fails costs two cheap calls per search."""
    return RunJob.status.in_(("pending", "failed")) | (
        (RunJob.status == "processing") & (RunJob.claimed_at < stale_before)
    )


async def job_ids_already_seen(
    session: AsyncSession,
    user_id: UUID,
    job_ids: list[UUID],
    stale_before: datetime,
    judged_hash: str,
) -> set[UUID]:
    """Jobs this user is done with under the current profile, decided on, or that a live call
    is working on right now.

    A job the user decided on (saved, discarded, applied) is never judged again by a search,
    whatever the profile: its decision list shows the verdict it has, and `explain_match` or a
    draft judges it again when the user opens it. A job judged with another profile is not
    seen: the user changed what they look for, so the search judges it again. A job an earlier
    run left without a verdict (the host timed out, the user walked away, it failed) is not seen
    either: a new search takes it over. Jobs left over a previous cap have no row at all.
    """
    rows = await session.scalars(
        select(RunJob.job_id).where(
            RunJob.user_id == user_id,
            RunJob.job_id.in_(job_ids),
            ~_unfinished(stale_before),
            RunJob.screening_hash == judged_hash,
        )
    )
    decided = await session.scalars(
        select(Decision.job_id).where(Decision.user_id == user_id, Decision.job_id.in_(job_ids))
    )
    return set(rows) | set(decided)


async def job_ids_judged_before(
    session: AsyncSession, user_id: UUID, job_ids: list[UUID]
) -> set[UUID]:
    """Jobs this user already has a verdict for: queued again, they were judged with another
    profile, so the user has seen them and they are not new."""
    rows = await session.scalars(
        select(RunJob.job_id).where(
            RunJob.user_id == user_id, RunJob.job_id.in_(job_ids), RunJob.status == "done"
        )
    )
    return set(rows)


async def job_ids_left_unfinished(
    session: AsyncSession, user_id: UUID, job_ids: list[UUID], stale_before: datetime
) -> set[UUID]:
    """Jobs an earlier run of this user left waiting for screening."""
    rows = await session.scalars(
        select(RunJob.job_id).where(
            RunJob.user_id == user_id,
            RunJob.job_id.in_(job_ids),
            _unfinished(stale_before),
        )
    )
    return set(rows)


async def take_over_unfinished(
    session: AsyncSession,
    user_id: UUID,
    run_id: UUID,
    job_ids: list[UUID],
    stale_before: datetime,
) -> None:
    """Remove the waiting rows that the new run now carries.

    A job must wait in one run only: left in the old one, a `screen_batch` on it would process
    the same job twice. The condition is checked again in the DELETE, so a row a live call
    claimed in the meantime stays where it is.
    """
    await session.execute(
        delete(RunJob).where(
            RunJob.user_id == user_id,
            RunJob.run_id != run_id,
            RunJob.job_id.in_(job_ids),
            _unfinished(stale_before),
        )
    )


async def create_run(
    session: AsyncSession,
    user_id: UUID,
    plan: SearchPlan,
    selection: Selection,
    funnel: dict[str, Any],
    now: datetime,
    judged_hash: str,
) -> SearchRun:
    """Save the run with a `pending` row per job to screen and a `done` row per discard, each
    recording the profile it was selected or discarded with."""
    run = SearchRun(
        id=uuid4(),
        user_id=user_id,
        kind="search",
        plan=plan.to_json(),
        expires_at=now + timedelta(hours=RUN_TTL_HOURS),
        funnel=funnel,
    )
    session.add(run)
    await session.flush()  # the run must exist before the rows that point to it

    position = 0
    for candidate in selection.to_screen:
        position += 1
        session.add(
            RunJob(
                run_id=run.id,
                job_id=candidate.job_id,
                user_id=user_id,
                position=position,
                screening_hash=judged_hash,
            )
        )
    for candidate, reason in selection.discarded:
        position += 1
        session.add(
            RunJob(
                run_id=run.id,
                job_id=candidate.job_id,
                user_id=user_id,
                position=position,
                status="done",
                prefilter_reason=reason,
                prefilter_detail=selection.details.get(candidate.job_id, ""),
                screened_at=now,
                screening_hash=judged_hash,
            )
        )
    await session.flush()
    return run


async def create_single_run(
    session: AsyncSession, user_id: UUID, job_id: UUID, now: datetime
) -> SearchRun:
    """A run of one job, judged now: how a job is judged again outside a search."""
    run = SearchRun(
        id=uuid4(),
        user_id=user_id,
        kind="single",
        plan={"job_id": str(job_id)},
        expires_at=now + timedelta(hours=RUN_TTL_HOURS),
    )
    session.add(run)
    await session.flush()
    session.add(RunJob(run_id=run.id, job_id=job_id, user_id=user_id, position=1))
    await session.flush()
    return run


async def list_run(
    session: AsyncSession, user_id: UUID, status: str, judged_hash: str, now: datetime
) -> SearchRun | None:
    """The run that judged a decided list again with this profile, while it can still be used.

    One per list and profile: a job that fails in it is shown with its old verdict instead of
    starting another run, which would fail again and send the host round in a loop."""
    return await session.scalar(
        select(SearchRun)
        .where(
            SearchRun.user_id == user_id,
            SearchRun.kind == "single",
            SearchRun.plan["list"].astext == status,
            SearchRun.plan["judged_hash"].astext == judged_hash,
            SearchRun.expires_at > now,
        )
        .order_by(SearchRun.created_at.desc())
        .limit(1)
    )


async def create_list_run(
    session: AsyncSession,
    user_id: UUID,
    status: str,
    judged_hash: str,
    job_ids: list[UUID],
    now: datetime,
    stale_before: datetime,
) -> SearchRun:
    """A run of the jobs of one decided list (saved, applied, archived) judged with another
    profile: how a list the user asks for is judged with today's profile. Like a `single` run,
    it is outside any search, so it marks nothing new and asks no review questions."""
    run = SearchRun(
        id=uuid4(),
        user_id=user_id,
        kind="single",
        plan={"list": status, "judged_hash": judged_hash},
        expires_at=now + timedelta(hours=RUN_TTL_HOURS),
    )
    session.add(run)
    await session.flush()
    await take_over_unfinished(session, user_id, run.id, job_ids, stale_before)
    for position, job_id in enumerate(job_ids, start=1):
        session.add(RunJob(run_id=run.id, job_id=job_id, user_id=user_id, position=position))
    await session.flush()
    return run


async def pending_jobs(session: AsyncSession, run_id: UUID) -> int:
    """Jobs of the run no call has taken yet."""
    count = await session.scalar(
        select(func.count()).where(RunJob.run_id == run_id, RunJob.status == "pending")
    )
    return count or 0


async def load_run(session: AsyncSession, user_id: UUID, run_id: str, now: datetime) -> SearchRun:
    """The user's run, or the error that says why it cannot be used.

    A run of another user is reported as not found: its existence is not the caller's business.
    """
    try:
        run = await session.scalar(
            select(SearchRun).where(SearchRun.id == UUID(run_id), SearchRun.user_id == user_id)
        )
    except ValueError:  # not a UUID
        run = None
    if run is None:
        raise RunNotFoundError()
    if run.expires_at <= now:
        raise RunExpiredError()
    return run


# Funnel counters that screening adds up across the calls of a run.
_SCREENING_COUNTERS = (
    "screened", "screen_errors", "extraction_cache_hits", "llm_calls", "input_tokens",
    "output_tokens", "screen_ms", "deadline_cuts", "requirements", "requirements_by_code",
    "atoms_linked", "atoms_asked",
)  # fmt: skip


async def add_screening_counters(
    session: AsyncSession, run_id: UUID, counters: dict[str, int]
) -> None:
    """Add to the funnel in one statement, so simultaneous calls never overwrite each other."""
    pairs = ", ".join(
        f"'{name}', COALESCE((funnel->>'{name}')::int, 0) + :{name}" for name in _SCREENING_COUNTERS
    )  # the names are constants above, never user input
    await session.execute(
        text(
            f"UPDATE search_runs SET funnel = funnel || jsonb_build_object({pairs}) "
            "WHERE id = :run_id"
        ),
        {"run_id": run_id, **{name: counters.get(name, 0) for name in _SCREENING_COUNTERS}},
    )


async def mark_run_done(session: AsyncSession, run_id: UUID) -> None:
    await session.execute(
        update(SearchRun)
        .where(SearchRun.id == run_id, SearchRun.status == "running")
        .values(status="done")
    )


async def has_search_runs(session: AsyncSession, user_id: UUID) -> bool:
    """Whether the user has verdicts that a profile change makes stale."""
    return bool(await session.scalar(select(exists().where(SearchRun.user_id == user_id))))


async def gaps_asked_before(session: AsyncSession, user_id: UUID, run_id: UUID) -> set[str]:
    """What the user's other searches already asked, on any day. The run's own questions are
    not here, so they stay the same from one round of it to the next."""
    rows = await session.scalars(
        select(SearchRun.asked_gaps).where(SearchRun.user_id == user_id, SearchRun.id != run_id)
    )
    return {key for asked in rows for key in asked}


async def record_asked_gaps(session: AsyncSession, run_id: UUID, keys: list[str]) -> None:
    """Add what this round asked to what earlier rounds of the same search asked."""
    if not keys:
        return
    asked = await session.scalar(select(SearchRun.asked_gaps).where(SearchRun.id == run_id))
    merged = list(dict.fromkeys([*(asked or []), *keys]))
    await session.execute(update(SearchRun).where(SearchRun.id == run_id).values(asked_gaps=merged))
