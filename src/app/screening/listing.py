"""Read the jobs a user already has a verdict for, one page of cards at a time.

A page starts after the last card of the one before (`cursor`): deciding on cards never shifts
what comes next.

Each job is shown with the user's most recent finished row across all their runs, so a job
seen in several searches appears once, with its latest judgement. A latest verdict made with
another profile is left out: the next search judges again whatever it still brings, and what it
no longer brings (a role the user dropped, a closed or pasted job) should stop showing. So the
page says only whether the profile changed after the user's last search, never how many
verdicts it hides: most of them may never come back, and a count would never go down. A job
its source no longer lists (see `freshness`) is left out too, and so is one past the profile's
maximum age.

A job the user decided on (saved, archived, applied) leaves these lists for its decision's own
list (`list_decided_jobs`), which keeps it whatever its age or the profile it was judged with:
the user's own record must not lose a job to either.

A card is `new` when it arrived with the user's latest search that brought new jobs: a search
that only judged known jobs again (after the user answered questions) must not take the mark
away from jobs they have not seen yet. Nothing is new on the user's first search.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql import Subquery

from src.app.jobs.freshness import Cutoffs, still_listed
from src.app.screening.cards import OLDER_PROFILE_BADGE, job_card, title_only_card
from src.app.screening.cursor import BAD_CURSOR, Cursor, as_key, encode
from src.core.errors import InvalidInputError
from src.core.job_age import too_old
from src.core.job_order import most_useful_first
from src.db.models import Decision, Job, RunJob, SearchRun
from src.models.decisions import DecisionStatus
from src.models.job_card import JobCard

TriageStatus = Literal["to_review", "filtered"]


@dataclass(frozen=True)
class JudgedPage:
    items: list[JobCard]
    total: int  # in this status, all pages
    new_total: int  # cards marked new, all pages
    # The profile changed after the user's last search: what it judged is hidden until a
    # search judges it again.
    profile_changed: bool
    no_longer_listed: int  # left out: their source has not confirmed them recently enough
    first_number: int  # the number of the first card: 11 on the page after 1-10
    next_after: str  # the cursor of the next page; "" when this is the last one


@dataclass(frozen=True)
class JudgedJobs:
    ordered: list[tuple[RunJob, Job]]  # the list, in its order
    no_longer_listed: int  # left out: their source has not confirmed them recently enough


async def judged_jobs(
    session: AsyncSession,
    user_id: UUID,
    status: TriageStatus,
    current_hash: str,
    now: datetime,
    target_roles: tuple[str, ...] = (),
    cutoffs: Cutoffs | None = None,
    max_age_days: int | None = None,
) -> JudgedJobs:
    """Every undecided job in `status`, in the list's order.

    `to_review`: most useful first (`core.job_order`). `filtered`: the newest first.
    """
    latest = _latest_verdicts(user_id)
    row = aliased(RunJob, latest)
    left_out = or_(row.prefilter_reason != "", row.eligibility == "not_eligible")
    decided = select(Decision.job_id).where(Decision.user_id == user_id)
    in_status = (left_out if status == "filtered" else ~left_out) & row.job_id.not_in(decided)

    rows = await session.execute(
        select(row, Job)
        .join(Job, Job.id == row.job_id)
        .where(in_status, row.screening_hash == current_hash)
    )
    # Ordered in Python: title relevance (the last tiebreak) is not something SQL can compute.
    # A user has at most a few hundred judged jobs, so reading them all to sort one page is cheap.
    judged = [
        (run_job, job)
        for run_job, job in rows.all()
        if max_age_days is None or not too_old(job.posted_at, job.first_seen_at, now, max_age_days)
    ]
    listed = [
        pair for pair in judged if still_listed(pair[1].source, pair[1].last_seen_at, cutoffs or {})
    ]
    ordered = sorted(listed, key=lambda pair: _order(*pair, status, target_roles))
    return JudgedJobs(ordered, len(judged) - len(listed))


async def list_judged_jobs(
    session: AsyncSession,
    user_id: UUID,
    status: TriageStatus,
    limit: int,
    after: Cursor | None,
    current_hash: str,
    now: datetime,
    target_roles: tuple[str, ...] = (),
    cutoffs: Cutoffs | None = None,
    max_age_days: int | None = None,
) -> JudgedPage:
    """One page of the undecided jobs in `status`, starting after the cursor's card, with what
    was left out and why."""
    jobs = await judged_jobs(
        session, user_id, status, current_hash, now, target_roles, cutoffs, max_age_days
    )
    last_search = await _last_search_hash(session, user_id)
    new_ids = (
        await _newest_batch(session, user_id, [job.id for _, job in jobs.ordered])
        if status == "to_review"
        else set()
    )
    keyed = [(as_key(_order(*pair, status, target_roles)), pair) for pair in jobs.ordered]
    rest = [(key, pair) for key, pair in keyed if _comes_after(key, after)]
    page = rest[:limit]
    items = [job_card(run_job, job, new=job.id in new_ids) for _, (run_job, job) in page]
    shown = after.shown if after else 0
    return JudgedPage(
        items,
        len(jobs.ordered),
        len(new_ids),
        last_search is not None and last_search != current_hash,
        jobs.no_longer_listed,
        shown + 1,
        encode(page[-1][0], shown + len(page)) if len(rest) > len(page) else "",
    )


async def list_decided_jobs(
    session: AsyncSession,
    user_id: UUID,
    status: DecisionStatus,
    limit: int,
    after: Cursor | None,
    current_hash: str,
    cutoffs: Cutoffs | None = None,
    target_roles: tuple[str, ...] = (),
) -> JudgedPage:
    """One page of the jobs the user decided on with `status`, starting after the cursor's card,
    in the list to review's order (`core.job_order`): what they ask of a decision list is
    which one to apply to or to take back, and the date of a decision is not on the card.

    No maximum age, and a verdict made with another profile is shown with a badge: this is the
    user's record of what they did. A job its source no longer lists (or one never judged)
    shows only what it can, its title, and goes last.
    """
    latest = _latest_verdicts(user_id)
    row = aliased(RunJob, latest)
    rows = await session.execute(
        select(Job, row)
        .select_from(Decision)
        .join(Job, Job.id == Decision.job_id)
        .outerjoin(row, row.job_id == Decision.job_id)
        .where(Decision.user_id == user_id, Decision.status == status)
    )
    # Ordered in Python, as the list to review: a user decides on at most a few hundred jobs.
    keyed = sorted(
        (as_key(_decided_order(job, run_job, cutoffs or {}, target_roles)), (job, run_job))
        for job, run_job in rows.all()
    )
    rest = [(key, pair) for key, pair in keyed if _comes_after(key, after)]
    page = rest[:limit]
    items = [
        _decided_card(job, run_job, status, current_hash, cutoffs or {})
        for _, (job, run_job) in page
    ]
    shown = after.shown if after else 0
    next_after = encode(page[-1][0], shown + len(page)) if len(rest) > len(page) else ""
    return JudgedPage(items, len(keyed), 0, False, 0, shown + 1, next_after)


async def stale_decided_jobs(
    session: AsyncSession,
    user_id: UUID,
    status: DecisionStatus,
    current_hash: str,
    cutoffs: Cutoffs | None = None,
) -> list[UUID]:
    """The jobs of a decision list whose verdict was made with another profile (or that have
    none), latest decision first; only the ones their source still lists, since a closed job
    shows its title alone and may not be judged again."""
    latest = _latest_verdicts(user_id)
    row = aliased(RunJob, latest)
    rows = await session.execute(
        select(Job)
        .select_from(Decision)
        .join(Job, Job.id == Decision.job_id)
        .outerjoin(row, row.job_id == Decision.job_id)
        .where(
            Decision.user_id == user_id,
            Decision.status == status,
            or_(row.job_id.is_(None), row.screening_hash != current_hash),
        )
        .order_by(Decision.updated_at.desc(), Decision.job_id)
    )
    return [
        job.id
        for job in rows.scalars()
        if still_listed(job.source, job.last_seen_at, cutoffs or {})
    ]


async def decided_jobs(
    session: AsyncSession,
    user_id: UUID,
    statuses: tuple[DecisionStatus, ...],
    cutoffs: Cutoffs | None = None,
) -> list[tuple[Job, DecisionStatus]]:
    """The jobs the user decided on with one of `statuses` that their source still lists (a
    closed one shows only its title), by status in the order given, the latest decision first."""
    rows = await session.execute(
        select(Job, Decision.status)
        .join(Decision, Decision.job_id == Job.id)
        .where(Decision.user_id == user_id, Decision.status.in_(statuses))
        .order_by(Decision.updated_at.desc(), Decision.job_id)
    )
    listed = [
        (job, status)
        for job, status in rows.all()
        if still_listed(job.source, job.last_seen_at, cutoffs or {})
    ]
    return sorted(listed, key=lambda pair: statuses.index(pair[1]))  # type: ignore[arg-type]


def _comes_after(key: list[Any], after: Cursor | None) -> bool:
    """Whether a card goes after the cursor's; a cursor of another list does not compare."""
    try:
        return after is None or key > after.key
    except TypeError:
        raise InvalidInputError(BAD_CURSOR) from None


def _decided_card(
    job: Job, run_job: RunJob | None, decision: DecisionStatus, current_hash: str, cutoffs: Cutoffs
) -> JobCard:
    listed = still_listed(job.source, job.last_seen_at, cutoffs)
    if run_job is None or not listed:
        return title_only_card(job, decision, no_longer_listed=not listed)
    card = job_card(run_job, job)
    card.decision = decision
    if run_job.screening_hash != current_hash:
        card.badges = [OLDER_PROFILE_BADGE, *card.badges]
    return card


async def open_verdicts(
    session: AsyncSession, user_id: UUID, judged_with: Collection[str]
) -> list[RunJob]:
    """The user's latest verdicts on the jobs they may apply to, without the archived ones:
    what a count of "your open jobs" is about. No source is asked, so it never shows a job.
    Only verdicts judged with one of the profile fingerprints in `judged_with`."""
    latest = _latest_verdicts(user_id)
    row = aliased(RunJob, latest)
    archived = select(Decision.job_id).where(
        Decision.user_id == user_id, Decision.status == "archived"
    )
    rows = await session.scalars(
        select(row).where(
            row.screening_hash.in_(tuple(judged_with)),
            row.prefilter_reason == "",
            row.eligibility.in_(("eligible", "doubtful")),
            row.job_id.not_in(archived),
        )
    )
    return list(rows)


async def demand_hashes(session: AsyncSession, user_id: UUID, current_hash: str) -> set[str]:
    """The fingerprints whose verdicts count the jobs the user is searching: today's profile and
    the one their last search judged with. Telling a skill changes the profile and nothing is
    judged again until the next search, so today's alone would leave only the job in view;
    older ones are of roles the user dropped or of jobs no search brings any more."""
    last = await _last_search_hash(session, user_id)
    return {current_hash, last} if last else {current_hash}


async def _last_search_hash(session: AsyncSession, user_id: UUID) -> str | None:
    """The profile fingerprint the user's last search judged with (None before any search).
    Every row of a search records it, discards included, from the moment the search saves it."""
    return await session.scalar(
        select(RunJob.screening_hash)
        .join(SearchRun, SearchRun.id == RunJob.run_id)
        .where(RunJob.user_id == user_id, SearchRun.kind == "search", RunJob.screening_hash != "")
        .order_by(SearchRun.created_at.desc())
        .limit(1)
    )


def _latest_verdicts(user_id: UUID) -> Subquery:
    """The user's most recent finished row for each job, across all their runs."""
    return (
        select(RunJob)
        .ext(distinct_on(RunJob.job_id))
        .where(RunJob.user_id == user_id, RunJob.status == "done")
        .order_by(RunJob.job_id, RunJob.screened_at.desc().nulls_last())
        .subquery()
    )


async def _newest_batch(session: AsyncSession, user_id: UUID, job_ids: list[UUID]) -> set[UUID]:
    """Of `job_ids`, the ones the user's latest search that brought any of them judged first.

    Empty when that search is the user's first: on a first search every job would be "new".
    """
    if not job_ids:
        return set()
    first_search = await session.execute(
        select(RunJob.job_id, SearchRun.id, SearchRun.created_at)
        .join(SearchRun, SearchRun.id == RunJob.run_id)
        .where(
            RunJob.user_id == user_id,
            RunJob.status == "done",
            RunJob.job_id.in_(job_ids),
            SearchRun.kind == "search",
        )
        .order_by(RunJob.job_id, SearchRun.created_at)
        .ext(distinct_on(RunJob.job_id))
    )
    first_run = {job_id: (run_id, created) for job_id, run_id, created in first_search.all()}
    if not first_run:
        return set()
    newest_run, newest_at = max(first_run.values(), key=lambda run: run[1])
    earliest_search = await session.scalar(
        select(func.min(SearchRun.created_at)).where(
            SearchRun.user_id == user_id, SearchRun.kind == "search"
        )
    )
    if newest_at == earliest_search:
        return set()
    return {job_id for job_id, (run_id, _) in first_run.items() if run_id == newest_run}


def _order(
    run_job: RunJob, job: Job, status: TriageStatus, target_roles: tuple[str, ...]
) -> tuple[tuple[int, int, float, int], str, str]:
    """`filtered`: the newest first. `to_review`: as `core.job_order` says."""
    if status == "filtered":
        newest = -(job.posted_at.timestamp() if job.posted_at else 0.0)
        return (0, 0, newest, 0), job.title, str(job.id)
    key = most_useful_first(
        run_job.eligibility, run_job.fit_band, job.posted_at, job.title, target_roles
    )
    return key, job.title, str(job.id)


def _decided_order(
    job: Job, run_job: RunJob | None, cutoffs: Cutoffs, target_roles: tuple[str, ...]
) -> tuple[int, tuple[int, int, float, int], str, str]:
    """A decision list's order: the list to review's, with the jobs that show only their title
    (closed, or never judged) last."""
    title_only = run_job is None or not still_listed(job.source, job.last_seen_at, cutoffs)
    eligibility, band = (None, None) if run_job is None else (run_job.eligibility, run_job.fit_band)
    key = most_useful_first(eligibility, band, job.posted_at, job.title, target_roles)
    return int(title_only), key, job.title, str(job.id)
