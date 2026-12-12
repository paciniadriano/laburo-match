"""One Opik span per model call, opened by `llm.run`, inside the trace of the tool that made it."""

import asyncio

import pytest
from opik.api_objects.local_recording import _LocalRecordingHandle

from src import llm
from src.core.errors import LLMOutputError
from src.core.observability import observed_tool
from src.core.usage import cost_usd
from src.llm.backend import Usage
from tests.factories import make_facts
from tests.fakes.fake_llm import FakeLLM, InvalidOutput
from tests.fakes.opik_recorder import recording_traces


async def _extract(ctx: object, run_id: str) -> str:
    await llm.run("job_extraction", "Frontend developer at Acme, remote from anywhere")
    return "done"


async def test_a_model_call_is_a_span_of_its_tool_with_tokens_and_cost_but_no_text(
    fake_llm: FakeLLM, opik_traces: _LocalRecordingHandle
):
    fake_llm.script("job_extraction", make_facts())

    await observed_tool("screen_batch", _extract)(ctx=None, run_id="run-1")

    (trace,) = opik_traces.trace_trees
    (span,) = trace.spans
    assert (span.name, span.type, span.provider) == ("job_extraction", "llm", "openai")
    assert span.usage is not None and span.usage["prompt_tokens"] == 100
    assert span.usage["completion_tokens"] == 20
    assert span.model is not None
    assert span.total_cost == pytest.approx(cost_usd(span.model, Usage(100, 20)))
    assert span.metadata is not None
    assert (span.metadata["attempts"], span.metadata["reasoning_effort"]) == (1, "none")
    assert len(span.metadata["version_hash"]) == 64
    assert (span.input, span.output) == (None, None)  # the posting could be a pasted, private one


async def test_a_retry_stays_one_span_and_counts_both_attempts(
    fake_llm: FakeLLM, opik_traces: _LocalRecordingHandle
):
    fake_llm.script("job_extraction", InvalidOutput(), make_facts())

    await observed_tool("screen_batch", _extract)(ctx=None, run_id="run-1")

    (span,) = opik_traces.trace_trees[0].spans
    assert span.metadata is not None and span.metadata["attempts"] == 2
    assert span.usage is not None and span.usage["prompt_tokens"] == 200


async def test_a_failed_call_keeps_what_it_cost(
    fake_llm: FakeLLM, opik_traces: _LocalRecordingHandle
):
    fake_llm.script("job_extraction", InvalidOutput(), InvalidOutput())

    with pytest.raises(LLMOutputError):
        await observed_tool("screen_batch", _extract)(ctx=None, run_id="run-1")

    (span,) = opik_traces.trace_trees[0].spans
    assert span.error_info is not None and span.error_info["exception_type"] == "LLMOutputError"
    assert span.usage is not None and span.usage["prompt_tokens"] == 200


async def test_with_pii_capture_the_span_keeps_what_the_model_read_and_answered(
    fake_llm: FakeLLM,
):
    facts = make_facts()
    fake_llm.script("job_extraction", facts)

    with recording_traces(capture_pii=True) as recorded:
        await observed_tool("screen_batch", _extract)(ctx=None, run_id="run-1")
        (span,) = recorded.trace_trees[0].spans

    assert span.input == {"text": "Frontend developer at Acme, remote from anywhere"}
    assert span.output == facts.model_dump(mode="json")


async def test_parallel_calls_of_a_round_all_hang_from_its_trace(
    fake_llm: FakeLLM, opik_traces: _LocalRecordingHandle
):
    """The day-1 check: a screening round runs its jobs with `asyncio.gather`, and each task
    copies the context, where the SDK keeps the current trace."""
    fake_llm.script("job_extraction", *(make_facts() for _ in range(10)))  # two rounds of 5

    async def _round(ctx: object, run_id: str) -> str:
        await asyncio.gather(*(llm.run("job_extraction", f"posting {i}") for i in range(5)))
        return "done"

    await observed_tool("screen_batch", _round)(ctx=None, run_id="run-1")
    await observed_tool("screen_batch", _round)(ctx=None, run_id="run-1")  # the next round

    first, second = opik_traces.trace_trees
    assert [len(first.spans), len(second.spans)] == [5, 5]
    assert {first.thread_id, second.thread_id} == {"run-1"}
