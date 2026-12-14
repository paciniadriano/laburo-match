"""The terminal client's Opik traces: one per turn, spans for model and tool calls, no text by
default (the in-memory recorder: nothing is sent)."""

from typing import Any

import pytest
from fastmcp.client.client import CallToolResult
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from mcp.types import ContentBlock, TextContent
from opik.api_objects.local_recording import _LocalRecordingHandle

from client.agent import run_turn
from client.tracing import MODEL_SPAN, TURN_TRACE, TracedModel, TracedTools, traced_turn
from src.core.usage import cost_usd
from src.llm.backend import Usage
from tests.fakes.fake_chat_model import ScriptedChatModel, call
from tests.fakes.opik_recorder import recording_traces

MODEL = "gpt-6-luna"
USAGE = {
    "input_tokens": 1000,
    "output_tokens": 50,
    "total_tokens": 1050,
    "input_token_details": {"cache_read": 800},
}


class FakeTools:
    def __init__(self, result: CallToolResult) -> None:
        self.result = result

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None, *, raise_on_error: bool = True
    ) -> CallToolResult:
        return self.result


def _result(text: str = "", data: dict[str, Any] | None = None, error: bool = False):
    content: list[ContentBlock] = [TextContent(type="text", text=text)] if text else []
    return CallToolResult(
        content=content, structured_content=data, meta=None, data=None, is_error=error
    )


def _policy(history: list[BaseMessage]) -> AIMessage:
    if isinstance(history[-1], ToolMessage):
        return AIMessage(content="Here they are.", usage_metadata=USAGE)  # pyright: ignore[reportArgumentType]
    reply = call("explain_match", "c1", job_id="j-1", feedback="my words", page=2)
    reply.usage_metadata = USAGE  # pyright: ignore[reportAttributeAccessIssue]
    return reply


async def _turn(model_name: str = MODEL, result: CallToolResult | None = None) -> str:
    model = TracedModel(ScriptedChatModel(_policy), model_name, "low")
    tools = TracedTools(FakeTools(result or _result(data={"fit": "High"})))
    history: list[BaseMessage] = [SystemMessage("rules")]
    return await traced_turn(
        "session-1", "find jobs", lambda: run_turn(model, tools, history, "find jobs")
    )


async def test_a_turn_is_a_trace_of_the_session_with_its_model_and_tool_calls_and_no_text(
    opik_traces: _LocalRecordingHandle,
):
    assert await _turn() == "Here they are."

    (trace,) = opik_traces.trace_trees
    assert (trace.name, trace.thread_id) == (TURN_TRACE, "session-1")
    assert (trace.input, trace.output) == (None, None)
    assert [(s.name, s.type) for s in trace.spans] == [
        (MODEL_SPAN, "llm"), ("explain_match", "tool"), (MODEL_SPAN, "llm"),
    ]  # fmt: skip
    first, tool, _ = trace.spans
    assert (first.input, first.output, tool.output) == (None, None, None)
    assert tool.input == {"job_id": "j-1", "page": 2}  # ids and numbers, never the user's words
    assert tool.metadata == {"is_error": False}


async def test_a_model_call_carries_its_tokens_cached_tokens_and_cost(
    opik_traces: _LocalRecordingHandle,
):
    await _turn()

    span = opik_traces.trace_trees[0].spans[0]
    assert span.model == MODEL
    assert span.usage is not None and span.usage["prompt_tokens"] == 1000
    assert span.metadata is not None and span.metadata["cached_tokens"] == 800
    assert span.total_cost == pytest.approx(cost_usd(MODEL, Usage(1000, 50, 800)))


async def test_a_model_with_no_price_keeps_its_tokens_without_a_cost(
    opik_traces: _LocalRecordingHandle,
):
    await _turn(model_name="some-other-model")

    span = opik_traces.trace_trees[0].spans[0]
    assert span.usage is not None and span.usage["completion_tokens"] == 50
    assert span.total_cost is None


async def test_a_tool_error_records_its_code(opik_traces: _LocalRecordingHandle):
    await _turn(result=_result("[JOB_NOT_FOUND] Pass the job_id from the card.", error=True))

    tool = opik_traces.trace_trees[0].spans[1]
    assert tool.metadata == {"is_error": True, "error_code": "JOB_NOT_FOUND"}


async def test_with_pii_capture_the_trace_keeps_the_messages_and_the_results():
    with recording_traces(capture_pii=True) as recorded:
        await _turn()
        (trace,) = recorded.trace_trees

    assert (trace.input, trace.output) == ({"text": "find jobs"}, {"text": "Here they are."})
    first, tool, second = trace.spans
    assert first.input == {"text": "find jobs"}  # the system prompt is not repeated
    assert second.input == {"text": '{"fit": "High"}'}  # only what is new since the last answer
    assert tool.output == {"text": '{"fit": "High"}'}
    assert tool.input is not None and tool.input["feedback"] == "my words"


async def test_without_a_key_nothing_is_traced():
    assert await _turn() == "Here they are."  # no recorder: the wrappers pass straight through
