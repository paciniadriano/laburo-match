"""Every log line of a tool call carries its correlation id, the tool and the Opik trace id,
and a slow call logs a warning."""

import asyncio
import io
import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import replace

import pytest
from opik.api_objects.local_recording import _LocalRecordingHandle

from src.core import observability
from src.core.logging import JsonFormatter, log_fields
from src.core.observability import observed_tool

work_logger = logging.getLogger("tests.call_logs")


@pytest.fixture
def lines() -> Iterator[Callable[[], list[dict]]]:
    """Reads the JSON lines logged so far, formatted as they were written (like stdout)."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    previous_level, root.level = root.level, logging.INFO
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    root.removeHandler(handler)
    root.level = previous_level


async def _screen(ctx: object, run_id: str) -> str:
    async def worker(number: int) -> None:
        work_logger.info("job judged", extra={"job": number})

    await asyncio.gather(worker(1), worker(2))  # the workers of a round log too
    return "done"


def test_fields_are_added_inside_the_block_and_nested_blocks_add_to_them():
    formatter = JsonFormatter()

    def line() -> dict:
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
        return json.loads(formatter.format(record))

    with log_fields(call_id="abc", tool="list_jobs"):
        with log_fields(trace_id="t-1"):
            inner = line()
        outer = line()
    after = line()

    assert (inner["call_id"], inner["tool"], inner["trace_id"]) == ("abc", "list_jobs", "t-1")
    assert "trace_id" not in outer and outer["call_id"] == "abc"
    assert "call_id" not in after


async def test_every_line_of_a_call_shares_its_id_and_another_call_gets_another(
    lines: Callable[[], list[dict]],
):
    await observed_tool("screen_batch", _screen)(ctx=None, run_id="run-1")
    await observed_tool("screen_batch", _screen)(ctx=None, run_id="run-1")

    judged = [line for line in lines() if line["message"] == "job judged"]
    assert len(judged) == 4 and {line["tool"] for line in judged} == {"screen_batch"}
    first, second = {judged[0]["call_id"], judged[1]["call_id"]}, {judged[2]["call_id"]}
    assert len(first) == 1 and first != second
    assert "trace_id" not in judged[0]  # Opik off: no trace to point at


async def test_with_opik_on_each_line_names_the_calls_trace(
    lines: Callable[[], list[dict]], opik_traces: _LocalRecordingHandle
):
    await observed_tool("screen_batch", _screen)(ctx=None, run_id="run-1")

    (trace,) = opik_traces.trace_trees
    judged = [line for line in lines() if line["message"] == "job judged"]
    assert {line["trace_id"] for line in judged} == {trace.id}


async def test_a_call_past_the_threshold_logs_a_warning(
    lines: Callable[[], list[dict]], monkeypatch: pytest.MonkeyPatch
):
    await observed_tool("screen_batch", _screen)(ctx=None, run_id="run-1")
    assert not [line for line in lines() if line["message"] == "slow tool call"]

    slow = replace(observability._options, slow_seconds=0.0)  # every call is slower than 0 s
    monkeypatch.setattr(observability, "_options", slow)
    await observed_tool("screen_batch", _screen)(ctx=None, run_id="run-1")

    (warning,) = [line for line in lines() if line["message"] == "slow tool call"]
    assert (warning["level"], warning["tool"]) == ("WARNING", "screen_batch")
    assert warning["seconds"] >= 0
