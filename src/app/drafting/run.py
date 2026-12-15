"""Run one version of a draft on its LangGraph thread: start it, or resume it where it stopped.

The thread is `{draft_id}:{version}`. LangGraph saves the input as soon as a run starts, so a
thread with a checkpoint is resumed with `None` (finished steps come back from the checkpoint)
and only a thread without one starts with the input. A finished or failed thread is deleted:
the result is copied to the `drafts` row, and no CV or posting text stays in the checkpoint
tables.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from src.app.drafting.graph import DraftPaused, draft_workflow
from src.app.drafting.inputs import DraftContext
from src.core.progress import Progress, no_progress
from src.models.profile import WritingStyle


def thread_id(draft_id: UUID, version: int) -> str:
    return f"{draft_id}:{version}"


async def run_version(
    checkpointer: AsyncPostgresSaver,
    thread: str,
    start: dict[str, Any],
    context: DraftContext,
    style: WritingStyle,
    may_start: Callable[[], bool],
    progress: Progress = no_progress,
) -> dict[str, Any] | None:
    """The finished draft's output, or None when the call ran out of time (resumed next call).

    Any failure deletes the thread before it propagates, so the next call starts the version
    afresh instead of resuming a run that failed.
    """
    config = RunnableConfig(configurable={"thread_id": thread})
    workflow = draft_workflow(checkpointer, context, style, may_start, progress)
    started = await checkpointer.aget_tuple(config) is not None
    try:
        output = await workflow.ainvoke(None if started else start, config, durability="sync")
    except DraftPaused:
        return None
    except Exception:
        await checkpointer.adelete_thread(thread)
        raise
    await checkpointer.adelete_thread(thread)
    return output
