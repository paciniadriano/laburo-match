"""`screen_batch`: one time-boxed round of extraction and eligibility over a run's queue.

Read it as the steps of the tool. Unlike `search_jobs` it manages its own transactions: each
claim must be committed before the slow work starts (other calls have to see it), and every
parallel worker needs a session of its own, so it receives the session factory.
"""

from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.matching.common_gaps import asked_keys
from src.app.profile.store import load_judging_profile
from src.app.screening.discard_reasons import discard_lines, empty_search_hint
from src.app.screening.report import build_list_result, build_screen_result
from src.app.screening.round import RoundLimits, screen_round
from src.app.screening.screen import ScreenStats
from src.app.screening.screening_hash import screening_hash
from src.app.search.runs import (
    add_screening_counters,
    gaps_asked_before,
    load_run,
    mark_run_done,
    record_asked_gaps,
)
from src.config.settings import Settings
from src.core import clock
from src.core.progress import Progress, no_progress
from src.models.screening import ScreenBatchResult


async def screen_batch_tool(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    user_id: UUID,
    run_id: str,
    progress: Progress = no_progress,
) -> ScreenBatchResult:
    now = clock.now()

    # 1. The run must be the user's and still usable; screening needs the user's profile, and
    #    each verdict records which profile it was made with. Its sources are not asked: a
    #    round shows no job, and list_jobs confirms them with their source before showing them.
    async with sessions() as session:
        run = await load_run(session, user_id, run_id, now)
        judging = await load_judging_profile(session, user_id)
    judged_hash = screening_hash(judging)

    # 2. One round: workers take the next jobs, most relevant first, for at most
    #    SCREEN_ROUND_SECONDS; jobs still needing extraction only while there is time to finish
    #    them. Jobs left unfinished when the time is up, or when the host cancels the call, go
    #    back to the queue.
    limits = RoundLimits(
        seconds=settings.screen_round_seconds,
        workers=settings.llm_concurrency,
        max_jobs=settings.screen_max_jobs_per_call,
        stale_after_seconds=settings.claim_stale_seconds,
        extraction_seconds=settings.extraction_expected_seconds,
    )
    started = anyio.current_time()
    stats = await screen_round(
        sessions, run.id, user_id, judging, judged_hash, limits, now, progress
    )
    elapsed_ms = int((anyio.current_time() - started) * 1000)

    # 3. A decision list judged again reports only how far it is: its jobs are no search's.
    if list_status := run.plan.get("list", ""):
        async with sessions() as session:
            await add_screening_counters(session, run.id, _funnel_counters(stats, elapsed_ms))
            result = await build_list_result(session, run.id, list_status)
            if result.status == "done":
                await mark_run_done(session, run.id)
            await session.commit()
        return result

    # 4. Record what this call did and report the best jobs judged so far, with the common
    #    gaps no earlier search asked; remember the ones asked now. Once every job is analyzed,
    #    each reason jobs were left out is said with its values and what would change it, and
    #    a search that ends with no job open to the user leads with the main one.
    async with sessions() as session:
        await add_screening_counters(session, run.id, _funnel_counters(stats, elapsed_ms))
        asked = await gaps_asked_before(session, user_id, run.id)
        result = await build_screen_result(
            session,
            run.id,
            user_id,
            judged_hash,
            asked_before=asked,
            judged_again=run.funnel.get("judged_again", 0),
        )
        if result.status == "done":
            result.discard_reasons = discard_lines(
                result.discarded, judging, settings.job_max_age_days
            )
        if result.status == "done" and not (result.eligible_total or result.doubtful_total):
            result.next_step_hint += empty_search_hint(
                result.discarded, judging, settings.job_max_age_days
            )
        await record_asked_gaps(session, run.id, asked_keys(result.common_gaps))
        if result.status == "done":
            await mark_run_done(session, run.id)
        await session.commit()
    return result


def _funnel_counters(stats: ScreenStats, elapsed_ms: int) -> dict[str, int]:
    return {
        "screen_ms": elapsed_ms,  # summed over rounds: the time to tune the round and concurrency
        "screened": stats.screened,
        "screen_errors": stats.errors,
        "deadline_cuts": stats.cuts,  # many of them: the provider is slower than a round allows
        "extraction_cache_hits": stats.cache_hits,
        "llm_calls": stats.llm_calls,
        "input_tokens": stats.input_tokens,
        "output_tokens": stats.output_tokens,
        "requirements": stats.requirements,
        "requirements_by_code": stats.requirements_by_code,
        "atoms_linked": stats.atoms_linked,
        "atoms_asked": stats.atoms_asked,
    }
