"""`search_jobs`: fetch, store, filter and queue jobs for one user.

Read it as the steps of the tool; each one is a named function in `app/`. It does not commit:
the caller owns the transaction, so a search is saved whole or not at all.
"""

from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.store import upsert_shared_jobs
from src.app.screening.screening_hash import screening_hash
from src.app.search.fetch import complete_from_index, fetch_all
from src.app.search.hint import search_next_step
from src.app.search.plan import build_plan
from src.app.search.runs import (
    create_run,
    job_ids_already_seen,
    job_ids_left_unfinished,
    take_over_unfinished,
)
from src.app.search.selection import select_for_screening
from src.config.constants import SEARCH_FETCH_LIMIT
from src.config.settings import Settings
from src.core import clock
from src.core.errors import ProfileRequiredError
from src.db.models import Profile
from src.models.profile import Constraints, Exclusions, Preferences
from src.models.search import SearchSummary
from src.sources.base import JobSource, SourceQuery


async def search_jobs_tool(
    session: AsyncSession,
    sources: list[JobSource],
    settings: Settings,
    user_id: UUID,
    max_new: int = 300,
) -> SearchSummary:
    # 1. Only a complete profile can search.
    profile = await session.get(Profile, user_id)
    if profile is None or not profile.is_complete:
        raise ProfileRequiredError()
    preferences = Preferences.model_validate(profile.preferences)
    exclusions = Exclusions.model_validate(profile.exclusions)
    constraints = Constraints.model_validate(profile.constraints)
    now = clock.now()
    # Every row of this run records the profile it was judged with.
    judged_hash = screening_hash(constraints, tuple(preferences.target_roles or ()), exclusions)

    # 2. Plan, ask the sources for what is due (the query index answers the rest), store what
    #    they returned, and add what the index already knew.
    plan = build_plan(preferences)
    query = SourceQuery(
        max_jobs=SEARCH_FETCH_LIMIT,
        target_roles=plan.target_roles,
        country=constraints.country or "",
        accepted_modalities=tuple(constraints.accepted_modalities or ()),
    )
    fetched = await fetch_all(session, sources, query, now)
    stored = await upsert_shared_jobs(session, fetched.jobs, now)
    gathered = await complete_from_index(session, fetched, stored, now)
    stored = gathered.candidates

    # 3. Keep what this user has not judged yet (including what an earlier run left waiting),
    #    then filter, rank and cap it.
    job_ids = [job.job_id for job in stored]
    stale_before = now - timedelta(seconds=settings.claim_stale_seconds)
    seen = await job_ids_already_seen(session, user_id, job_ids, stale_before, judged_hash)
    fresh = [job for job in stored if job.job_id not in seen]
    unfinished = await job_ids_left_unfinished(session, user_id, job_ids, stale_before)
    selection = select_for_screening(
        fresh,
        plan.target_roles,
        now,
        max_age_days=exclusions.max_job_age_days or settings.job_max_age_days,
        limit=max(1, min(max_new, settings.max_new_jobs_per_search)),
        country=constraints.country,
        accepted_modalities=tuple(constraints.accepted_modalities or ()),
        excluded_companies=tuple(exclusions.companies or ()),
        excluded_keywords=tuple(exclusions.keywords or ()),
    )

    # 4. Save the run, take over the unfinished rows it now carries, and report.
    to_screen_ids = {job.job_id for job in selection.to_screen}
    in_run_ids = to_screen_ids | {job.job_id for job, _ in selection.discarded}
    funnel = {
        "fetched": len(stored),
        "by_source": gathered.by_source,
        "already_seen": len(seen),
        "carried_over": len(unfinished & to_screen_ids),
        "discarded": selection.discard_counts,
        "to_screen": len(selection.to_screen),
        "over_cap": len(selection.left_for_later),
    }
    run = await create_run(session, user_id, plan, selection, funnel, now, judged_hash)
    await take_over_unfinished(
        session, user_id, run.id, list(unfinished & in_run_ids), stale_before
    )
    return SearchSummary(
        run_id=str(run.id),
        **funnel,
        plan_summary=plan.summary(),
        warnings=fetched.warnings,
        next_step_hint=search_next_step(
            len(selection.to_screen), len(selection.left_for_later), funnel["carried_over"]
        ),
    )
