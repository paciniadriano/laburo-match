"""The MCP contract of the tools: names, descriptions, parameters and hints. No logic here.

Descriptions are written for the host's model, so they say *when* to call the tool and *what
to do next*. Annotations are hints to the host, never security: every guard is in server code.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations

from src.config.data.known_sites import blocked_site_names
from src.core.errors import UsageLimitError
from src.core.observability import observed_tool
from src.core.spending import ensure_budget, take_daily
from src.models.account import DeleteMyDataResult
from src.models.build_profile import BuildProfileResult
from src.models.decisions import DecisionStatus, FitWrong, RecordDecisionResult
from src.models.drafting import DraftApplicationResult
from src.models.explain import ExplainMatchResult
from src.models.listing import ListJobsResult, ListStatus
from src.models.posting_qa import AskJobsResult, AskPostingResult
from src.models.screening import ScreenBatchResult
from src.models.search import SearchSummary
from src.models.update_profile import UpdateProfileResult
from src.models.workflow import WorkflowInstructions
from src.prompts import fragments, next_steps
from src.prompts.workflow import Workflow, workflow_text
from src.routers.context import app_state, caller_subject, current_user_id, user_session
from src.routers.error_mapping import maps_domain_errors
from src.routers.progress import progress_for
from src.tools.analyze_posting import analyze_posting_tool
from src.tools.ask_jobs import ask_jobs_tool
from src.tools.ask_posting import ask_posting_tool
from src.tools.build_profile import build_profile_tool
from src.tools.delete_my_data import delete_my_data_tool
from src.tools.draft_application import draft_application_tool
from src.tools.explain_match import explain_match_tool
from src.tools.list_jobs import list_jobs_tool
from src.tools.record_decision import record_decision_tool
from src.tools.screen_batch import screen_batch_tool
from src.tools.search_jobs import search_jobs_tool
from src.tools.update_profile import update_profile_tool


def _analyze_posting_description() -> str:
    """Built from `known_sites.py`, the single list of sites the server never reads."""
    return (
        "Judge a job posting the user shares, as a link you read or as text they paste: can "
        "they apply from where they live, and how "
        "well do they fit?\n\n"
        "Pass the posting's full text in `text`. The server never opens links: if the user "
        "shares a link, read the page with your own web tools when you have them and pass its "
        "full text as written, never a summary: one sentence can decide where they may work "
        "from (if the page cannot be read whole, ask the user to paste it). Except for "
        f"{blocked_site_names()}: there ask the user to paste it. When you ask, say why in one "
        "line (that site's rules, or the page would not load whole). `url` "
        "is kept only as the link to apply. Pass in `company` the employer's name exactly as the "
        "posting writes it, when you can tell; it is kept only if the text contains it. The job "
        "stays private to the user. Returns the "
        "same full explanation as explain_match."
    )


def _list_jobs_description() -> str:
    """Carries `fragments.SAID_AS_YOURS`, also in the server's instructions: a host may not
    read those, and every job search shows cards."""
    return (
        "Show the user's jobs as cards: the one place jobs are shown.\n\n"
        '`status="to_review"` lists the jobs the user may apply to and has not decided on, the '
        "most useful first, with `new=true` on those their latest search brought; "
        '`"filtered"` lists what was left out, each with the reason, so the user can check it; '
        '`"saved"`, `"applied"` and `"archived"` list the user\'s own decisions, the latest '
        "first. Pages of `limit` cards (at most 50); for the next page pass `after` exactly as "
        "this page's `next_after` gave it (empty starts the list again). Cards are numbered "
        f"from `first_number`. Read-only. {fragments.SAID_AS_YOURS}."
    )


def _draft_application_description() -> str:
    """Built with `next_steps.ONE_LETTER_AT_A_TIME`, the sentence the result's hint and the
    recipe say too: read before the call, it is where the host decides how many letters."""
    return (
        "Write the application for a job the user saved: a cover letter, answers to the "
        "questions the posting asks, and suggestions for their CV, all from their own profile."
        "\n\n"
        "Call it when the user asks to prepare or write the application for a saved job. Pass "
        "the job_id from the card, never its position; save the job first with record_decision "
        "if it is not saved. One job per call: "
        f"{next_steps.ONE_LETTER_AT_A_TIME}. With status 'in_progress', call again with the "
        "same job_id. To change a finished draft, pass the user's requests in `feedback`, in "
        "their words. Calling again without feedback returns the stored draft. When the user "
        "changed the letter by hand before sending it, pass it in `sent_letter` exactly as they "
        "pasted it, never rewritten or rebuilt from changes they describe (if they only "
        "describe them, ask them to paste the letter): it is kept as their letter, with no "
        "model call."
    )


def register_mcp_tools(mcp: FastMCP) -> None:
    def tool(**options: Any) -> Callable[[Callable[..., Awaitable[Any]]], Any]:
        """`mcp.tool` plus the error translation and the call's observation (log fields, slow
        warning, Opik trace), so no tool can be registered without them. The observation wraps
        the translation, so the trace records the stable error code the host sees."""

        def register(function: Callable[..., Awaitable[Any]]) -> Any:
            observed = observed_tool(options["name"], maps_domain_errors(function))
            return mcp.tool(**options)(observed)

        return register

    @tool(
        name="build_profile",
        annotations=ToolAnnotations(
            readOnlyHint=False,  # creates the account and profile row on first use
            destructiveHint=False,
            idempotentHint=True,  # the same CV is never read twice; repeating returns the same
            openWorldHint=False,
        ),
    )
    async def build_profile(ctx: Context, new_upload_link: bool = False) -> BuildProfileResult:
        """Start or review the user's profile from their CV. Call it first when setting up.

        Without a CV it returns a personal upload link (valid 15 minutes): give it to the user
        and call again once they say it is uploaded. With a CV it returns what the CV shows
        (experience, skills, education, languages), the profile as it is saved now (`saved`)
        and the questions to ask, all at once. Use it too when the user asks what their profile
        holds, or how to improve their CV: `cv_review` lists changes to their base CV that
        their open jobs reward. It saves nothing: answers go through update_profile. Set
        `new_upload_link=true` only when the user wants to replace their CV.
        """
        state = app_state(ctx)
        async with user_session(state, create_user=True) as (session, user_id):
            return await build_profile_tool(session, state.settings, user_id, new_upload_link)

    @tool(
        name="update_profile",
        annotations=ToolAnnotations(
            readOnlyHint=False,  # applying writes the profile
            destructiveHint=False,  # previewed and confirmed first; evidence is never deleted
            idempotentHint=False,  # a preview is applied once; a second apply is an error
            openWorldHint=False,
        ),
    )
    async def update_profile(
        ctx: Context, change: str = "", apply: bool = False, change_id: str = ""
    ) -> UpdateProfileResult:
        """Change the user's profile in two steps, with their confirmation in between.

        1. Pass the user's answer in `change`, in their own words, whole (all their answers to
        the review questions at once), each numbered answer next to what it answers
        ("Python: yes, in my last job", never "1-Yes": the server never sees your list).
        Nothing is saved: you get a preview and a change_id.
        Show it, including anything not applied or not understood.
        2. Only after the user confirms, call again with `apply=true` and that `change_id`.
        A correction is a new preview, never an apply: send the correction together with
        everything they said before that still stands, not the correction alone. The server
        reads it next to the preview it answers, but do not rely on that. On
        PROFILE_CHANGED, preview again.
        An "about me" for their letters goes exactly as the user wrote it: never summarize,
        translate or improve it.
        """
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            if not apply:  # a preview reads the request with the model; applying one does not
                await ensure_budget()
            return await update_profile_tool(session, user_id, change, apply, change_id)

    @tool(
        name="search_jobs",
        annotations=ToolAnnotations(
            readOnlyHint=False,  # creates a search run
            destructiveHint=False,
            idempotentHint=False,  # a second call may find new jobs and makes a new run
            openWorldHint=True,  # asks external job sources
        ),
    )
    async def search_jobs(ctx: Context, max_new: int = 300) -> SearchSummary:
        """Find new jobs for the user's profile and queue them for analysis.

        Fast: it only collects and filters postings; it does not say whether the user can
        apply. Requires a complete profile. It queues every new job that passes the filters;
        leave `max_new` at its default unless the user asks for fewer. Afterwards call
        screen_batch with the returned run_id.
        """
        state = app_state(ctx)
        await progress_for(ctx)("Asking the job sources…")
        async with user_session(state) as (session, user_id):
            await ensure_budget()
            if not await take_daily("searches", state.settings.user_daily_searches):
                raise UsageLimitError("searches")
            return await search_jobs_tool(session, state.sources, state.settings, user_id, max_new)

    @tool(
        name="screen_batch",
        annotations=ToolAnnotations(
            readOnlyHint=False,  # records verdicts
            destructiveHint=False,
            idempotentHint=True,  # repeating a call never redoes finished work
            openWorldHint=False,
        ),
    )
    async def screen_batch(ctx: Context, run_id: str) -> ScreenBatchResult:
        """Judge the next jobs of a search run: can the user apply, and how well do they fit?

        Takes the run_id returned by search_jobs. Each call works for about 25 seconds, most
        relevant jobs first, and returns totals and the questions to ask, never the jobs:
        list_jobs shows them. With questions, ask them before showing any job, since the
        answers change the cards. While its hint says jobs are not analyzed yet, call it
        again at once with the same run_id, showing nothing in between: every job of the
        search is analyzed before the totals. Eligibility is an estimate from the posting
        text, never legal advice.
        """
        state = app_state(ctx)
        user_id = await current_user_id(state)
        await ensure_budget()
        return await screen_batch_tool(
            state.sessions, state.settings, user_id, run_id, progress_for(ctx)
        )

    @tool(
        name="list_jobs",
        description=_list_jobs_description(),
        annotations=ToolAnnotations(
            readOnlyHint=True,  # reads verdicts, never changes them
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=True,  # may confirm with Get on Board that its jobs are still listed
        ),
    )
    async def list_jobs(
        ctx: Context, status: ListStatus = "to_review", limit: int = 10, after: str = ""
    ) -> ListJobsResult:
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            return await list_jobs_tool(
                session, state.sources, state.settings, user_id, status, limit, after
            )

    @tool(
        name="explain_match",
        annotations=ToolAnnotations(
            readOnlyHint=False,  # judges the job again when the profile changed since
            destructiveHint=False,
            idempotentHint=True,  # asking twice gives the same explanation
            openWorldHint=True,  # may confirm with Get on Board that the job is still listed
        ),
    )
    async def explain_match(ctx: Context, job_id: str) -> ExplainMatchResult:
        """Explain one job in full: can the user apply, and how well do they fit, and why.

        Call it when the user asks about a card ("why Medium?", "tell me about the third
        one"). Pass the job_id from the card, never its position. Returns the verdict with its
        quotes, a table of every requirement (met, partial or missing, the evidence behind it,
        and similar experience worth naming), what the posting does not say, and how to apply.
        If the profile changed since the job was judged, it is judged again first (a few
        seconds). Eligibility is an estimate from the posting text, never legal advice.
        """
        state = app_state(ctx)
        user_id = await current_user_id(state)
        return await explain_match_tool(
            state.sessions, state.sources, state.settings, user_id, job_id
        )

    @tool(
        name="ask_posting",
        annotations=ToolAnnotations(
            readOnlyHint=True,  # answers from the job's text, changes nothing
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=True,  # may confirm with Get on Board that the job is still listed
        ),
    )
    async def ask_posting(ctx: Context, job_id: str, question: str) -> AskPostingResult:
        """Answer a question about one job from what the posting says ("do they pay in
        dollars?", "how many office days?").

        Pass the job_id from the card, never its position, and the user's question as they
        asked it. The status says whether the posting answers it, does not mention it, leaves
        it unclear or contradicts itself; quotes are verbatim from the posting (or marked as
        what the job board lists). It never guesses what the posting does not say. For a
        question about all their jobs, use ask_jobs.
        """
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            await ensure_budget()
            return await ask_posting_tool(session, state.sources, user_id, job_id, question)

    @tool(
        name="ask_jobs",
        annotations=ToolAnnotations(
            readOnlyHint=True,  # answers from the postings, changes nothing
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=True,  # may confirm with Get on Board that the jobs are still listed
        ),
    )
    # `[]` is never mutated (the tool only reads it); tool parameters take defaults, not None.
    async def ask_jobs(ctx: Context, question: str, job_ids: list[str] = []) -> AskJobsResult:  # noqa: B006
        """Ask one question about all the user's jobs at once ("which ones have a social
        impact?", "which pay in dollars?"): the ones to review, saved, applied and archived,
        never the filtered ones.

        Pass the user's question as they asked it, except a question for the jobs that lack
        something ("which are not about politics?"): ask it in the positive ("is it about
        politics?"), and the answer is every job but the ones returned. Returns the jobs whose
        posting answers it, each with the answer, verbatim quotes and the list it is in, and
        only a count of the postings that do not, with their companies. For a
        follow-up about some of those jobs only, pass their job_ids. It never guesses what a
        posting does not say. Takes up to about 25 seconds.
        """
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            await ensure_budget()
            return await ask_jobs_tool(
                session,
                state.sources,
                state.settings,
                user_id,
                question,
                job_ids,
                progress_for(ctx),
            )

    @tool(
        name="analyze_posting",
        description=_analyze_posting_description(),
        annotations=ToolAnnotations(
            readOnlyHint=False,  # stores the posting privately and judges it
            destructiveHint=False,
            idempotentHint=True,  # the same text again is the same job and the same verdict
            openWorldHint=False,  # the server never opens the link
        ),
    )
    async def analyze_posting(
        ctx: Context, text: str, url: str = "", company: str = ""
    ) -> ExplainMatchResult:
        state = app_state(ctx)
        user_id = await current_user_id(state)
        await ensure_budget()
        await progress_for(ctx)("Reading the posting and checking it against your profile…")
        return await analyze_posting_tool(
            state.sessions, state.settings, user_id, text, url, company
        )

    @tool(
        name="record_decision",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,  # recording again restores any earlier decision
            idempotentHint=True,  # the same decision twice leaves the same record
            openWorldHint=False,
        ),
    )
    async def record_decision(
        ctx: Context,
        job_ids: list[str],
        status: DecisionStatus,
        reason: str = "",
        eligibility_wrong: bool = False,
        fit_wrong: FitWrong = "",
    ) -> RecordDecisionResult:
        """Record what the user did with one or several jobs: 'saved' (interested),
        'archived' (out of the list to review: not interested, or just done with it) or
        'applied' (they sent their application).

        Call it when the user says so about cards ("save the 3", "archive the Acme one", also
        "discard it" or "not interested", "I applied to that one"). One call per status:
        "save the 2 and the 5, archive the rest" is one call with the two saved job_ids and
        another with the rest. Pass the job_ids from the cards, never their positions; if one
        is wrong, nothing is recorded and the error names it. `reason` is the user's reason in
        their own words, when they gave one. Set `eligibility_wrong` only when the user says
        the verdict on whether they can apply is wrong. Set `fit_wrong` to 'higher' or 'lower'
        only when the user still says the fit band is wrong after you checked its missing
        parts with them (explain_match, then update_profile for the ones they do have); it
        never changes the band. Both reports are about one job: pass only its job_id.
        Recording again replaces the earlier decision about the same job.
        """
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            return await record_decision_tool(
                session, user_id, job_ids, status, reason, eligibility_wrong, fit_wrong
            )

    @tool(
        name="draft_application",
        description=_draft_application_description(),
        annotations=ToolAnnotations(
            readOnlyHint=False,  # stores the draft
            destructiveHint=False,  # changes replace the draft the user asked to change
            idempotentHint=False,  # each round of changes writes a new version
            openWorldHint=True,  # may confirm with Get on Board that the job is still listed
        ),
    )
    async def draft_application(
        ctx: Context, job_id: str, feedback: str = "", sent_letter: str = ""
    ) -> DraftApplicationResult:
        state = app_state(ctx)
        user_id = await current_user_id(state)
        if not sent_letter.strip():  # pasting the letter they sent costs nothing
            await ensure_budget()
        return await draft_application_tool(
            state.sessions,
            state.sources,
            state.settings,
            state.checkpointer,
            user_id,
            job_id,
            feedback,
            sent_letter,
            progress_for(ctx),
        )

    @tool(
        name="delete_my_data",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=True,  # deletes the user's whole profile, history and letters
            idempotentHint=True,  # with the code again, nothing is left to delete
            openWorldHint=False,
        ),
    )
    async def delete_my_data(ctx: Context, confirmation_code: str = "") -> DeleteMyDataResult:
        """Delete everything this server stores about the user: profile, CVs, searches,
        verdicts, saved and applied jobs, letters and the postings they pasted. Only when the
        user asks for it.

        Call it first with no code: nothing is deleted, and it returns what would be and a
        code. Show both, and ask the user to type the code themselves if they want to go
        ahead; then call it again with the code they typed, never with one you chose. It
        cannot be undone.
        """
        state = app_state(ctx)
        return await delete_my_data_tool(
            state.sessions,
            state.settings,
            state.checkpointer,
            caller_subject(state),
            confirmation_code,
        )

    @tool(
        name="get_workflow_instructions",
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def get_workflow_instructions(
        workflow: Workflow = "review_jobs",
    ) -> WorkflowInstructions:
        """The full steps of a workflow, for hosts that do not show MCP prompts.

        'setup_profile': build the profile from the CV. 'review_jobs': search, see which jobs
        the user can apply to and how well they fit, explain and answer questions. Follow the
        steps in order and stop where they say STOP.
        """
        return WorkflowInstructions(workflow=workflow, instructions=workflow_text(workflow))
