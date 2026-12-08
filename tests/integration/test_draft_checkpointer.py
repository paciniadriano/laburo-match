"""The draft workflow's resume rests on this: a LangGraph entrypoint on the Postgres saver, cut
mid-way the way FastMCP cuts a call (an anyio scope), and invoked again with `None`, does not
run again a task that had finished. `durability="sync"` writes each task's result before the
next one starts; `"exit"` would leave nothing to resume (measured in the 6.3 spike)."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import anyio
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.func import entrypoint, task
from langgraph.types import RetryPolicy

from src.db.checkpointer import open_checkpointer, setup_checkpointer


@pytest.fixture
async def saver(test_database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """The server's own checkpointer: its tables as startup creates them, its own pool."""
    setup_checkpointer(test_database_url)
    async with open_checkpointer(test_database_url) as saver:
        yield saver


async def test_a_cut_workflow_resumes_without_running_a_finished_task_again(
    saver: AsyncPostgresSaver,
):
    calls = {"write": 0, "review": 0}
    review_may_finish = asyncio.Event()

    @task(retry_policy=RetryPolicy(max_attempts=1))
    async def write(job: str) -> str:
        calls["write"] += 1
        return f"letter for {job}"

    @task(retry_policy=RetryPolicy(max_attempts=1))
    async def review(letter: str) -> str:
        calls["review"] += 1
        await review_may_finish.wait()  # the call is cut while the review runs
        return f"{letter}, reviewed"

    @entrypoint(checkpointer=saver)
    async def draft(job: str) -> str:
        return await review(await write(job))

    thread_id = f"test-{uuid4()}"
    thread = RunnableConfig(configurable={"thread_id": thread_id})
    try:
        with anyio.move_on_after(0.5) as cut:
            await draft.ainvoke("job-1", thread, durability="sync")
        assert cut.cancelled_caught

        review_may_finish.set()
        result = await draft.ainvoke(None, thread, durability="sync")
    finally:
        await saver.adelete_thread(thread_id)

    assert result == "letter for job-1, reviewed"
    assert calls == {"write": 1, "review": 2}  # the writer is paid once; the cut step again
