"""The draft workflow: write, then rounds of checks and review with an edit, then the safety net.

Built on LangGraph's functional API. Each model call is a `@task`, whose result the Postgres
checkpointer saves as soon as it ends (`durability="sync"`), so a call that pauses or dies is
resumed by the next one with `ainvoke(None)` on the same thread, and a finished step is never
paid for twice. Everything else (the checks, the choice of the best draft, the safety net) is
plain code in the entrypoint: it runs again on every resume and gives the same answer.

Rounds: the checks and the reviewer list the rules the draft fails; with none, it is done;
otherwise the editor fixes them. A round that does not lower the count of failed rules ends the
loop and the best draft seen so far is kept, so an edit that made things worse never wins. At
most MAX_DRAFT_ITERATIONS rounds, then the safety net deletes what still fails a truthfulness
rule. A round of feedback is one edit of the user's previous draft with their request as the
fix, then the checks and the safety net, with no review: the user is the reviewer of that
round, and a checklist question could push against what they asked for.

Pacing: before each step the workflow asks `may_start()`; when there is no time left for a
whole step it raises `DraftPaused` and the call returns `in_progress`. That clock read lives
outside a task on purpose: it only decides when to stop, never what the draft says, so a resume
writes the same draft. A step that started is never cut, so every call moves the draft on.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.func import entrypoint, task
from langgraph.pregel import Pregel
from langgraph.types import RetryPolicy
from pydantic import BaseModel

from src import llm
from src.app.drafting.checks import CheckFailure, check_draft
from src.app.drafting.inputs import DraftContext
from src.app.drafting.safety_net import apply_safety_net
from src.config.constants import MAX_DRAFT_ITERATIONS
from src.llm.backend import Usage
from src.llm.tasks import DRAFT_EDIT, DRAFT_REVIEW, DRAFT_WRITE
from src.models.drafting import DraftContent, DraftReview
from src.models.profile import WritingStyle

# `llm.run` already gives an invalid answer one more try; a second layer would only multiply it.
_ONCE = RetryPolicy(max_attempts=1)


class DraftPaused(Exception):
    """No time left in this call for a whole step: the next call resumes the draft."""


# --- the model steps: their inputs and answers are plain JSON, which the checkpointer saves ----


@task(retry_policy=_ONCE)
async def write_step(model_input: str) -> dict[str, Any]:
    return _answer(await llm.run(DRAFT_WRITE.name, model_input))


@task(retry_policy=_ONCE)
async def review_step(model_input: str) -> dict[str, Any]:
    return _answer(await llm.run(DRAFT_REVIEW.name, model_input))


@task(retry_policy=_ONCE)
async def edit_step(model_input: str) -> dict[str, Any]:
    return _answer(await llm.run(DRAFT_EDIT.name, model_input))


def _answer(result: llm.LLMResult) -> dict[str, Any]:
    usage = result.usage
    return {
        "output": result.output.model_dump(mode="json"),
        "model": result.model,
        "usage": [usage.input_tokens, usage.output_tokens, usage.cached_tokens],
    }


# --- the workflow ------------------------------------------------------------------------------


@dataclass
class _Tally:
    """What the steps of this draft version cost, replayed ones included."""

    llm_calls: int = 0
    usage: Usage = field(default_factory=Usage)
    model: str = ""

    def take[T: BaseModel](self, answer: dict[str, Any], schema: type[T]) -> T:
        self.llm_calls += 1
        self.usage += Usage(*answer["usage"])
        self.model = answer["model"]
        return schema.model_validate(answer["output"])


@dataclass(frozen=True)
class _Scored:
    draft: DraftContent
    failed: int


def draft_workflow(
    checkpointer: BaseCheckpointSaver[Any],
    context: DraftContext,
    style: WritingStyle,
    may_start: Callable[[], bool],
) -> Pregel:
    """The workflow of one draft version. Its input is `{"previous": draft JSON or None,
    "feedback": str}`; its output is `finished()`'s dict."""

    async def step(run: Any, model_input: str, schema: type[BaseModel], tally: _Tally) -> Any:
        if not may_start():
            raise DraftPaused
        return tally.take(await run(model_input), schema)

    @entrypoint(checkpointer=checkpointer)
    async def workflow(start: dict[str, Any]) -> dict[str, Any]:
        tally = _Tally()
        if start["previous"] is not None:
            previous = DraftContent.model_validate(start["previous"])
            fix = f"source: user | the draft | {start['feedback']}"
            draft = await step(
                edit_step, _edit_input(context, previous, [fix]), DraftContent, tally
            )
            return finished(draft, context, style, 1, tally)

        draft = await step(write_step, context.text, DraftContent, tally)
        written = draft

        best: _Scored | None = None
        rounds = 0
        reviewed: list[dict[str, Any]] = []
        for _ in range(MAX_DRAFT_ITERATIONS):
            failures = check_draft(draft, context, style)
            review = await step(review_step, _review_input(context, draft), DraftReview, tally)
            reviewed.append(_round_json(failures, review))
            failed = len(failures) + len(review.failures)
            if best is not None and failed >= best.failed:
                draft = best.draft  # this round's edit did not help: keep the better draft
                break
            best = _Scored(draft, failed)
            if failed == 0:
                break
            rounds += 1
            fixes = _fix_lines(failures, review)
            draft = await step(edit_step, _edit_input(context, draft, fixes), DraftContent, tally)

        output = finished(draft, context, style, rounds, tally)
        return {**output, "first_draft": written.model_dump(mode="json"), "reviews": reviewed}

    return workflow


def finished(
    draft: DraftContent, context: DraftContext, style: WritingStyle, rounds: int, tally: _Tally
) -> dict[str, Any]:
    """The draft after the safety net, and what the eval and the measurement read.

    A first draft's output also carries the writer's draft before any edit and what each
    review round found failing (`first_draft`, `reviews`): what the drafts eval compares to
    tell whether the reviewer and the edits earn their calls.
    """
    failures = check_draft(draft, context, style)
    net = apply_safety_net(draft, failures)
    return {
        "content": net.draft.model_dump(mode="json"),
        "removed": [_failure_json(failure) for failure in net.removed],
        "form_failures": [_failure_json(f) for f in failures if not f.truthfulness],
        "edit_rounds": rounds,
        "llm_calls": tally.llm_calls,
        "usage": [tally.usage.input_tokens, tally.usage.output_tokens, tally.usage.cached_tokens],
        "model": tally.model,
    }


# --- what the reviewer and the editor read -----------------------------------------------------


def _review_input(context: DraftContext, draft: DraftContent) -> str:
    return f"{context.text}\n\n## DRAFT\n{draft.model_dump_json()}"


def _edit_input(context: DraftContext, draft: DraftContent, fixes: list[str]) -> str:
    return f"{_review_input(context, draft)}\n\n## FIXES\n" + "\n".join(fixes)


def _fix_lines(failures: list[CheckFailure], review: DraftReview) -> list[str]:
    checks = [f"source: check | {f.place} | {f.problem}" for f in failures]
    reviewed = [f"source: review | {f.where} | {f.problem} Fix: {f.fix}" for f in review.failures]
    return checks + reviewed


def _round_json(failures: list[CheckFailure], review: DraftReview) -> dict[str, Any]:
    """What one review round found failing: the code's rules and the reviewer's checklist."""
    rubric = [{"rule": f.rule, "where": f.where, "problem": f.problem} for f in review.failures]
    return {"checks": [_failure_json(failure) for failure in failures], "rubric": rubric}


def _failure_json(failure: CheckFailure) -> dict[str, str]:
    return {"rule": failure.rule, "where": str(failure.place), "problem": failure.problem}
