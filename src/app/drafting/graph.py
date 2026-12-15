"""The draft workflow: write, check in code, edit what fails, then the safety net.

Built on LangGraph's functional API. Each model call is a `@task`, whose result the Postgres
checkpointer saves as soon as it ends (`durability="sync"`), so a call that pauses or dies is
resumed by the next one with `ainvoke(None)` on the same thread, and a finished step is never
paid for twice. Everything else (the checks, the choice of the better draft, the safety net) is
plain code in the entrypoint: it runs again on every resume and gives the same answer.

The critic is code, never another model: the checks list the rules the draft fails, each with
a message the editor can act on ("States 7 years, but…", "Copy one of the job's gaps…"). A
draft that passes them is done after one call. Otherwise the editor fixes them and the checks
run again; an edit that does not lower the count of failed rules is dropped and the draft
before it kept, so an edit never makes things worse. At most MAX_DRAFT_ITERATIONS edits, then
the safety net deletes what still fails a truthfulness rule. A round of feedback is one edit of
the user's previous draft with their request as the fix, then the checks and the safety net.

Pacing: before each step the workflow asks `may_start()`; when there is no time left for a
whole step it raises `DraftPaused` and the call returns `in_progress`. That clock read lives
outside a task on purpose: it only decides when to stop, never what the draft says, so a resume
writes the same draft. A step that started is never cut, so every call moves the draft on.
"""

import time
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
from src.core.progress import Progress, no_progress
from src.llm.backend import Usage
from src.llm.tasks import DRAFT_EDIT, DRAFT_WRITE
from src.models.drafting import DraftContent
from src.models.profile import WritingStyle

# `llm.run` already gives an invalid answer one more try; a second layer would only multiply it.
_ONCE = RetryPolicy(max_attempts=1)


class DraftPaused(Exception):
    """No time left in this call for a whole step: the next call resumes the draft."""


# --- the model steps: their inputs and answers are plain JSON, which the checkpointer saves ----


@task(retry_policy=_ONCE)
async def write_step(model_input: str) -> dict[str, Any]:
    started = time.monotonic()
    return _answer(await llm.run(DRAFT_WRITE.name, model_input), started)


@task(retry_policy=_ONCE)
async def edit_step(model_input: str) -> dict[str, Any]:
    started = time.monotonic()
    return _answer(await llm.run(DRAFT_EDIT.name, model_input), started)


def _answer(result: llm.LLMResult, started: float) -> dict[str, Any]:
    """The answer as the checkpoint keeps it. Its duration is measured inside the task, so a
    resumed draft reports the time the step took when it ran, not zero."""
    usage = result.usage
    return {
        "output": result.output.model_dump(mode="json"),
        "model": result.model,
        "usage": [usage.input_tokens, usage.output_tokens, usage.cached_tokens],
        "seconds": round(time.monotonic() - started, 1),
    }


# --- the workflow ------------------------------------------------------------------------------


@dataclass
class _Tally:
    """What the steps of this draft version cost, replayed ones included."""

    llm_calls: int = 0
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    seconds: list[float] = field(default_factory=list)  # per step, in order

    def take[T: BaseModel](self, answer: dict[str, Any], schema: type[T]) -> T:
        self.llm_calls += 1
        self.usage += Usage(*answer["usage"])
        self.model = answer["model"]
        self.seconds.append(answer.get("seconds", 0.0))
        return schema.model_validate(answer["output"])


def draft_workflow(
    checkpointer: BaseCheckpointSaver[Any],
    context: DraftContext,
    style: WritingStyle,
    may_start: Callable[[], bool],
    progress: Progress = no_progress,
) -> Pregel:
    """The workflow of one draft version. Its input is `{"previous": draft JSON or None,
    "feedback": str}`; its output is `finished()`'s dict.

    `progress` hears each model step as it starts; a resumed run says again the steps it
    replays from the checkpoint, which only repeats a line."""

    async def step(run: Any, model_input: str, tally: _Tally, saying: str) -> DraftContent:
        if not may_start():
            raise DraftPaused
        await progress(saying)
        return tally.take(await run(model_input), DraftContent)

    @entrypoint(checkpointer=checkpointer)
    async def workflow(start: dict[str, Any]) -> dict[str, Any]:
        tally = _Tally()
        if start["previous"] is not None:
            previous = DraftContent.model_validate(start["previous"])
            fix = f"source: user | the draft | {start['feedback']}"
            draft = await step(
                edit_step,
                _edit_input(context, previous, [fix]),
                tally,
                "Rewriting it with your changes…",
            )
            # A link the user gives in their feedback, or gave in an earlier round (it is in the
            # draft they correct), is theirs to use.
            given = f"{start['feedback']}\n{previous.model_dump_json()}"
            return finished(draft, context, style, 1, tally, given)

        draft = await step(write_step, context.text, tally, "Writing the letter…")
        written = draft
        failures = check_draft(draft, context, style)
        checked = [_failures_json(failures)]
        edits = 0
        while failures and edits < MAX_DRAFT_ITERATIONS:
            fixes = [f"source: check | {f.place} | {f.problem}" for f in failures]
            edited = await step(
                edit_step,
                _edit_input(context, draft, fixes),
                tally,
                "Fixing what the checks found…",
            )
            edits += 1
            edited_failures = check_draft(edited, context, style)
            checked.append(_failures_json(edited_failures))
            if len(edited_failures) >= len(failures):
                break  # the edit did not help: keep the draft before it
            draft, failures = edited, edited_failures

        output = finished(draft, context, style, edits, tally)
        return {**output, "first_draft": written.model_dump(mode="json"), "checked": checked}

    return workflow


def finished(
    draft: DraftContent,
    context: DraftContext,
    style: WritingStyle,
    edits: int,
    tally: _Tally,
    given: str = "",
) -> dict[str, Any]:
    """The draft after the safety net, and what the eval and the measurement read.

    A first draft's output also carries the writer's draft before any edit and the rules each
    checked version failed, the writer's first (`first_draft`, `checked`): what the drafts eval
    reads to tell what the writer got wrong and what the edits fixed.
    """
    failures = check_draft(draft, context, style, given)
    net = apply_safety_net(draft, failures)
    return {
        "content": net.draft.model_dump(mode="json"),
        "removed": [_failure_json(failure) for failure in net.removed],
        "form_failures": [_failure_json(f) for f in failures if not f.truthfulness],
        "edit_rounds": edits,
        "llm_calls": tally.llm_calls,
        "usage": [tally.usage.input_tokens, tally.usage.output_tokens, tally.usage.cached_tokens],
        "model": tally.model,
        "step_seconds": tally.seconds,
    }


# --- what the editor reads ---------------------------------------------------------------------


def _edit_input(context: DraftContext, draft: DraftContent, fixes: list[str]) -> str:
    return f"{context.text}\n\n## DRAFT\n{draft.model_dump_json()}\n\n## FIXES\n" + "\n".join(fixes)


def _failures_json(failures: list[CheckFailure]) -> list[dict[str, str]]:
    return [_failure_json(failure) for failure in failures]


def _failure_json(failure: CheckFailure) -> dict[str, str]:
    return {"rule": failure.rule, "where": str(failure.place), "problem": failure.problem}
