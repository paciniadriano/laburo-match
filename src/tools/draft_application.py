"""`draft_application`: a cover letter, answers to the posting's questions and CV suggestions
for a job the user chose, written from their evidence and checked sentence by sentence.

Read it as the steps of the tool. One call at a time works on a draft (the lease); a call that
runs out of time returns `in_progress` and the next one resumes from the checkpoint. It manages
its own sessions, so none stays open while the model answers.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.decisions.store import get_decision, upsert_decision
from src.app.drafting.checklist import application_checklist
from src.app.drafting.closed import closed_job_letter
from src.app.drafting.lease import draft_lease
from src.app.drafting.load import load_draft_inputs
from src.app.drafting.result import additions_of, draft_result, in_progress_result
from src.app.drafting.run import run_version, thread_id
from src.app.drafting.sent import keep_sent_letter
from src.app.drafting.store import (
    ensure_draft,
    read_draft,
    save_failed,
    save_finished,
    sent_letters,
    start_new_version,
)
from src.app.jobs.showing import job_to_show
from src.app.profile.store import load_judging_profile
from src.app.screening.refresh import judge_with_current_profile
from src.app.search.plan import source_query
from src.config.constants import (
    DRAFT_FEEDBACK_MAX_CHARS,
)
from src.config.settings import Settings
from src.core import clock
from src.core.errors import (
    ApprovalRequiredError,
    DraftFailedError,
    InvalidInputError,
    JobNoLongerListedError,
)
from src.core.observability import name_trace_thread
from src.core.progress import Progress, no_progress
from src.models.drafting import DraftApplicationResult, DraftContent
from src.prompts import next_steps
from src.sources.base import JobSource

_DONE_HINT = (
    "Show the user the letter, the answers, the CV suggestions and the checklist as written. "
    "An addition (kind 'add') is theirs to write in their CV from their own words in `told`. "
    "Text in [brackets] is theirs to fill in: the draft never states pay, work authorization or "
    "where they live. Ask whether they want changes (call again with them in `feedback`) or "
    "whether it is ready. When they say they sent it: if they changed the letter by hand, ask "
    "them to paste it as they sent it and pass it in `sent_letter` exactly as pasted (never "
    "rewritten, never rebuilt from changes they describe), which also records the job as "
    "applied: their next letters learn their voice from it; if they sent it as written, call "
    "record_decision with status 'applied'. After asking about changes, "
    f"{next_steps.AFTER_DRAFT}. If they asked for more letters: "
    f"{next_steps.ONE_LETTER_AT_A_TIME}."
)
_NO_ABOUT_HINT = (
    " The profile has no 'about me': offer once, in one line, to add a few lines in their own "
    "words about who they are, what they mostly did and what interests them, for their "
    "letters (update_profile, their text word for word); a summary their CV opens with can be "
    f"pasted, if it is theirs. {next_steps.ABOUT_ME_USE}. Never wait for it to show the draft."
)
# Until the user has sent a letter, the one line after the draft also says why telling it
# matters: otherwise they learned it only after sending one (Azure session, 2026-12-16).
_FIRST_LETTERS_HINT = (
    " They have not sent a letter yet: add to that line, in half a line, that each letter they "
    "send teaches the next ones its length, and the ones they change teach them their voice."
)
_IN_PROGRESS_HINT = (
    "The draft is still being written. Tell the user it takes a few more seconds and call "
    "draft_application again with the same job_id."
)
_SENT_HINT = (
    "The letter as the user sent it is kept, and the job is recorded as applied: their next "
    "letters learn their voice and length from it. Tell them so in one line; do not show the "
    "draft again."
)
_SENT_LATER = (
    " The letter they sent was not kept: a new version was being written. Once it is done, "
    "call again with it in `sent_letter`."
)
_NO_LETTER_YET = (
    "This job has no finished letter yet: write it with draft_application first, and pass "
    "`sent_letter` once the user has sent it."
)
_BOTH = (
    "Pass either `feedback` (changes for a new version) or `sent_letter` (the letter as the "
    "user sent it), not both."
)
_FEEDBACK_LATER = (
    " The user's changes were not applied: the draft before them was still being written. "
    "Once it is done, call again with them in `feedback`."
)


async def draft_application_tool(
    sessions: async_sessionmaker[AsyncSession],
    sources: list[JobSource],
    settings: Settings,
    checkpointer: AsyncPostgresSaver,
    user_id: UUID,
    job_id: str,
    feedback: str = "",
    sent_letter: str = "",
    progress: Progress = no_progress,
) -> DraftApplicationResult:
    now = clock.now()
    feedback = feedback.strip()[:DRAFT_FEEDBACK_MAX_CHARS]
    if feedback and sent_letter.strip():
        raise InvalidInputError(_BOTH)

    # 1. A job the user chose (saved or applied), still listed by its source; a closed one
    #    only shows the letter they sent.
    async with sessions() as session:
        judging = await load_judging_profile(session, user_id)
        query = source_query(judging.target_roles, judging.constraints)
        try:
            job = await job_to_show(session, sources, query, user_id, job_id, now)
        except JobNoLongerListedError:
            # Only to read the letter they sent: a closed job is never written for again.
            if feedback or sent_letter.strip():
                raise
            if (sent := await closed_job_letter(session, user_id, job_id)) is None:
                raise
            return sent
        decision = await get_decision(session, user_id, job.id)
        if decision is None or decision.status == "archived":
            raise ApprovalRequiredError()
        draft = await ensure_draft(session, user_id, job.id, now)
        sent_one = bool(await sent_letters(session, user_id, job.id, limit=1))
        await session.commit()
    name_trace_thread(draft.id)  # every call on this draft, in one Opik thread
    # Each time they use the letter, while their profile has no "about me", it is offered; and
    # while they have sent none, why sending one is worth saying.
    has_about = any(item.kind == "about" for item in judging.evidence)
    done_hint = (
        _DONE_HINT
        + ("" if sent_one else _FIRST_LETTERS_HINT)
        + ("" if has_about else _NO_ABOUT_HINT)
    )

    # 2. The letter as the user sent it, pasted back: kept word for word, with no model call.
    #    Sending it is applying, so the job is recorded as applied: only applied jobs' letters
    #    teach the next ones, and a host that skips record_decision must not lose that.
    if sent_letter.strip():
        if "content" not in draft.content:
            raise InvalidInputError(_NO_LETTER_YET)
        stored = await keep_sent_letter(
            sessions, draft.id, sent_letter, now, settings.draft_lease_seconds
        )
        if stored is None:
            return in_progress_result(job, _IN_PROGRESS_HINT + _SENT_LATER)
        if decision.status != "applied":
            async with sessions() as session:
                await upsert_decision(
                    session,
                    user_id=user_id,
                    job_id=job.id,
                    status="applied",
                    reason=decision.reason,
                    eligibility_wrong=False,  # kept once made: the upsert ORs it
                    now=now,
                )
                await session.commit()
        return draft_result(job, stored, _SENT_HINT)

    # 3. A finished draft and no changes asked: the stored one, with no model call.
    if draft.status == "done" and not feedback:
        return draft_result(job, draft.content, done_hint)

    # 4. One call at a time per draft: a held one is being written right now.
    async with draft_lease(sessions, draft.id, now, settings.draft_lease_seconds) as held:
        if not held:
            return in_progress_result(job, _IN_PROGRESS_HINT)

        # 5. Read the row again under the lease; changes asked of a finished draft start a
        #    new version from it.
        async with sessions() as session:
            draft = await read_draft(session, draft.id)
            if draft.status == "done" and not feedback:
                return draft_result(job, draft.content, done_hint)
            new_round = draft.status == "done"
            if new_round:
                await start_new_version(session, draft, now)
            await session.commit()
        later = _FEEDBACK_LATER if feedback and not new_round else ""
        start: dict[str, Any] = {
            "previous": draft.content.get("content"),
            "feedback": feedback if new_round else "",
        }

        # 6. The verdict made with today's profile (the job is judged again if the profile
        #    changed), and what the draft is written from.
        judgement = await judge_with_current_profile(sessions, settings, user_id, job_id, now)
        async with sessions() as session:
            inputs = await load_draft_inputs(
                session,
                user_id,
                judgement.job,
                judgement.judging.evidence,
                now.date(),
                from_feedback=draft.version > 1,  # the user asked for this version's changes
            )
            await session.commit()

        # 7. Write, or resume, while a whole step fits in this call's time.
        budget = settings.draft_call_seconds - settings.draft_step_expected_seconds
        last_start = now + timedelta(seconds=budget)
        thread = thread_id(draft.id, draft.version)
        try:
            output = await run_version(
                checkpointer,
                thread,
                start,
                inputs.context,
                inputs.style,
                lambda: clock.now() <= last_start,
                progress,
            )
        except Exception as error:
            async with sessions() as session:
                kept = await save_failed(session, await read_draft(session, draft.id), now)
                await session.commit()
            raise DraftFailedError(kept_previous=kept) from error
        if output is None:
            return in_progress_result(job, _IN_PROGRESS_HINT + later)

        # 8. Add the CV additions code found and what to do before sending it, keep the
        #    finished draft and show it.
        output["additions"] = additions_of(inputs.context)
        output["checklist"] = application_checklist(
            judgement.job,
            judgement.row,
            inputs.apply_email,
            DraftContent.model_validate(output["content"]),
        )
        async with sessions() as session:
            await save_finished(session, await read_draft(session, draft.id), output, now)
            await session.commit()
        return draft_result(job, output, done_hint + later)
