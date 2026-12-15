"""Opik traces of the terminal client, in a project of their own (`CLIENT_PROJECT`).

One trace per user turn, in one thread per chat session. Inside a trace there is one span per
model call, with its tokens, cached tokens and cost (the orchestration's share of what a
session costs), and one span per tool call, with how long it took and whether it failed. The
server traces the same tool calls in its own project, with what happened inside them; the
client adds what the host's model costs and how long the user waited.

Text follows the server's rule (`OBS_CAPTURE_PII`): the user's messages, the model's answers
and the tool results are traced only with it. Without an Opik key every wrapper passes
straight through. Errors are recorded and raised again outside the trace block, as in
`core.observability`: the SDK logs a whole traceback for an exception raised inside one.
"""

from collections.abc import Awaitable, Callable
from typing import Any

import opik
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage

from client.agent import ChatModel, ToolCaller, result_text
from src.core.observability import (
    capturing_pii,
    error_code,
    llm_span,
    traced_input,
    tracing_on,
)
from src.core.usage import PRICES, cost_usd
from src.llm.backend import Usage
from src.llm.openai_backend import usage_from_message

CLIENT_PROJECT = "laburo-match-client"
MODEL_SPAN = "client_model"  # the name of every model call's span
TURN_TRACE = "turn"


class TracedModel:
    """The chat model, with one span per call."""

    def __init__(self, model: ChatModel, name: str, reasoning_effort: str) -> None:
        self._model = model
        self._name = name
        self._effort = reasoning_effort

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        with llm_span(MODEL_SPAN, self._name, self._effort, _new_text(messages)) as span:
            reply = await self._model.ainvoke(messages)
            if span.recording:
                usage = usage_from_message(reply)
                span.used(self._name, usage, _price(self._name, usage))
                span.answered(reply, attempts=1, version_hash="")
        return reply


class TracedTools:
    """The MCP client's tool calls, with one span per call."""

    def __init__(self, mcp: ToolCaller) -> None:
        self._mcp = mcp

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None, *, raise_on_error: bool = True
    ) -> Any:
        if not tracing_on():
            return await self._mcp.call_tool(name, arguments, raise_on_error=raise_on_error)
        failure: Exception | None = None
        result: Any = None
        with opik.start_as_current_span(
            name, type="tool", input=traced_input(arguments or {})
        ) as span:
            try:
                result = await self._mcp.call_tool(name, arguments, raise_on_error=raise_on_error)
            except Exception as error:
                failure = error
                span.error_info = _masked(error)
            else:
                text = result_text(name, result)
                span.metadata = {"is_error": result.is_error}
                if result.is_error:
                    span.metadata["error_code"] = error_code(text)
                if capturing_pii():
                    span.output = {"text": text}
        if failure is not None:
            raise failure
        return result


async def traced_turn(thread_id: str, user_text: str, answer: Callable[[], Awaitable[str]]) -> str:
    """One user turn as a trace of the session's thread; `answer` runs the turn."""
    if not tracing_on():
        return await answer()
    failure: Exception | None = None
    reply = ""
    with opik.start_as_current_trace(
        TURN_TRACE,
        input={"text": user_text} if capturing_pii() else None,
        thread_id=thread_id,
    ) as trace:
        try:
            reply = await answer()
        except Exception as error:
            failure = error
            trace.error_info = _masked(error)
        else:
            if capturing_pii():
                trace.output = {"text": reply}
    if failure is not None:
        raise failure
    return reply


def _new_text(messages: list[BaseMessage]) -> str:
    """What the model reads for the first time in this call: the user's message or the tool
    results since its last answer. The whole history would repeat in every span."""
    new: list[str] = []
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            break
        if not isinstance(message, SystemMessage):
            new.append(message.text)
    return "\n\n".join(reversed(new))


def _price(model: str, usage: Usage) -> float | None:
    """The client's model is any the user sets: one with no price keeps its tokens, no cost."""
    return cost_usd(model, usage) if model in PRICES else None


def _masked(error: Exception) -> Any:
    """The client's errors may quote what the user typed: the type only."""
    return {"exception_type": type(error).__name__, "message": "masked", "traceback": ""}
