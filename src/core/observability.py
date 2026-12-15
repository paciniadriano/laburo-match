"""Observability of tool calls: Opik traces, log fields and a warning for slow calls.

Opik is on only when `OPIK_API_KEY` is set, a no-op otherwise. The SDK traces by default and
would try to send to its cloud even without a key, so this module turns it off as soon as it
is imported; only `setup_observability` turns it on. The server, tests, CI and a user without
an Opik account then run the same code with no network traffic. (Its own error reporting and
analytics are switched off in `src/__init__.py`.) The configuration goes into the SDK's
in-memory session config, never into `~/.opik.config`: the key stays where every other secret
is, in the `.env` outside the repository.

`observed_tool` wraps every tool: its log lines carry a correlation id, the tool's name and
the trace id, a call slower than `SLOW_TOOL_WARNING_SECONDS` logs a warning, and with Opik on
the call is a trace. One span per model call (`llm_span`, opened by `llm.run`, the only path
to a model; LangChain's tracer is not used, since it always sends the prompt and the answer
whole). Calls that belong to one story share a thread: a search's rounds by `run_id`, a
draft's calls by `draft_id` (`name_trace_thread`). The model calls inside become spans of the
trace because the SDK keeps the current trace in a context variable, which every task
`asyncio.gather` starts copies.
"""

import functools
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Protocol, cast
from uuid import uuid4

import opik
from opik.api_objects.span import SpanData
from opik.config import update_session_config
from opik.tracing_runtime_config import is_tracing_active, set_tracing_active
from opik.types import ErrorInfoDict
from pydantic import BaseModel

from src.config.settings import Settings
from src.core.logging import log_fields
from src.core.security import LOCAL_SUBJECT, current_subject, user_hash

logger = logging.getLogger(__name__)

set_tracing_active(False)  # off until `setup_observability` finds a key


@dataclass(frozen=True)
class _Options:
    capture_pii: bool = False  # OBS_CAPTURE_PII: tool arguments and results in full
    user_key: str = ""  # the secret behind the user's hash
    slow_seconds: float = 30.0  # SLOW_TOOL_WARNING_SECONDS


_options = _Options()  # process-wide configuration, like the SDK's own; set at startup

_THREAD_FIELD = "run_id"
_ERROR_CODE = re.compile(r"^\[([A-Z_]+)\]")


def setup_observability(settings: Settings, project: str = "") -> bool:
    """Read the settings, and send traces to Opik when there is a key; True when tracing is on.

    `project` overrides the settings' one (the evals trace to their own project), and with
    neither the environment names it, so local runs never mix with production's."""
    global _options
    _options = _Options(
        capture_pii=settings.obs_capture_pii,
        user_key=settings.upload_signing_secret.get_secret_value(),
        slow_seconds=settings.slow_tool_warning_seconds,
    )
    key = settings.opik_api_key.get_secret_value()
    if not key:
        set_tracing_active(False)
        return False
    update_session_config("api_key", key)
    if settings.opik_workspace:
        update_session_config("workspace", settings.opik_workspace)
    update_session_config(
        "project_name", project or settings.opik_project or f"laburo-match-{settings.app_env}"
    )
    set_tracing_active(True)
    return True


def tracing_on() -> bool:
    return is_tracing_active()


def flush_traces() -> None:
    """Send what is still queued; called when the server stops."""
    if tracing_on():
        opik.flush_tracker()


def capturing_pii() -> bool:
    """Whether text (arguments, results, what a model read and answered) may be traced."""
    return _options.capture_pii


def name_trace_thread(thread: object) -> None:
    """Put the current tool call in the thread `thread` (a draft's id: its result carries only
    the job's). No-op without tracing."""
    if tracing_on():
        opik.update_current_trace(thread_id=str(thread))


def observed_tool[F: Callable[..., Awaitable[Any]]](name: str, tool: F) -> F:
    """Every call of `tool`: log fields, a warning when slow, and an Opik trace when on."""

    @functools.wraps(tool)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        started = time.monotonic()
        with log_fields(call_id=uuid4().hex[:12], tool=name):
            try:
                if not tracing_on():
                    return await tool(*args, **kwargs)
                return await _traced_call(name, tool, args, kwargs)
            finally:
                seconds = time.monotonic() - started
                if seconds > _options.slow_seconds:
                    # A host cuts a call at about 60 s: one past the threshold is near that.
                    logger.warning("slow tool call", extra={"seconds": round(seconds, 1)})

    return cast(F, wrapper)  # same signature (`wraps`), which is what FastMCP reads


async def _traced_call(
    name: str, tool: Callable[..., Awaitable[Any]], args: tuple[Any, ...], kwargs: dict[str, Any]
) -> Any:
    """One Opik trace for the call, named as the host sees the tool.

    Errors are recorded and raised again outside the trace block: the SDK logs a whole
    traceback for any exception raised inside it, and a domain error such as JOB_NOT_FOUND is
    an ordinary answer, not a crash."""
    failure: Exception | None = None
    result: Any = None
    subject = current_subject() or LOCAL_SUBJECT
    metadata = {"tool": name, "user": user_hash(subject, _options.user_key)}
    with opik.start_as_current_trace(name, input=traced_input(kwargs)) as trace:
        with log_fields(trace_id=trace.id):
            try:
                result = await tool(*args, **kwargs)
            except Exception as error:
                failure = error
                trace.error_info = _error_info(error)
                metadata["error_code"] = error_code(str(error))
            else:
                trace.output = _traced_output(result)
        trace.metadata = metadata
        trace.thread_id = trace.thread_id or _thread_id(kwargs, result)
    if failure is not None:
        raise failure
    return result


def traced_input(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """IDs, numbers and switches always; text only with PII capture (a pasted posting, a
    feedback or a profile answer is the user's own words). The MCP context is never data."""
    kept: dict[str, Any] = {}
    for key, value in arguments.items():
        if key == "ctx":
            continue
        if _options.capture_pii or key.endswith("_id") or isinstance(value, (bool, int, float)):
            kept[key] = value
    return kept


def _traced_output(result: Any) -> dict[str, Any] | None:
    """Results carry profile data, cards and letters: only with PII capture."""
    if not _options.capture_pii:
        return None
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    return {"result": result}


def _thread_id(arguments: Mapping[str, Any], result: Any) -> str | None:
    """The search the call belongs to: `screen_batch(run_id)` names it, `search_jobs` returns
    the run it created. A draft names its own (`name_trace_thread`)."""
    value = arguments.get(_THREAD_FIELD) or getattr(result, _THREAD_FIELD, None)
    return str(value) if value else None


def error_code(message: str) -> str:
    """The stable code of a domain error ("[JOB_NOT_FOUND] …"); anything else is internal."""
    found = _ERROR_CODE.match(message)
    return found.group(1) if found else "INTERNAL"


def _error_info(error: Exception) -> ErrorInfoDict:
    """A domain error's message is ours and meant for the user; any other, and any traceback,
    may quote data (the server log keeps the full one)."""
    code = error_code(str(error))
    message = str(error) if code != "INTERNAL" else "masked"
    return {"exception_type": type(error).__name__, "message": message, "traceback": ""}


class LLMSpan:
    """What `llm.run` tells the span of one model call as it goes; a no-op without tracing."""

    def __init__(self, span: SpanData | None = None) -> None:
        self._span = span

    @property
    def recording(self) -> bool:
        return self._span is not None

    def used(self, model: str, usage: _UsageLike, cost_usd: float | None) -> None:
        """Tokens and cost so far, every attempt included: a failed call is paid too. A model
        with no price (the client's may be any) keeps its tokens and no cost."""
        if self._span is None:
            return
        self._span.usage = {
            "prompt_tokens": usage.input_tokens,
            "completion_tokens": usage.output_tokens,
            "total_tokens": usage.input_tokens + usage.output_tokens,
        }
        if cost_usd is not None:
            self._span.total_cost = cost_usd
        self._span.metadata = (self._span.metadata or {}) | {
            "cached_tokens": usage.cached_tokens,
            "model": model,
        }

    def answered(self, output: BaseModel, attempts: int, version_hash: str) -> None:
        if self._span is None:
            return
        self._span.metadata = (self._span.metadata or {}) | {"attempts": attempts}
        if version_hash:  # the client's model has no task, so no version
            self._span.metadata["version_hash"] = version_hash
        if _options.capture_pii:
            self._span.output = output.model_dump(mode="json")


class _UsageLike(Protocol):  # `llm.backend.Usage`, without `core` importing the LLM package
    @property
    def input_tokens(self) -> int: ...
    @property
    def output_tokens(self) -> int: ...
    @property
    def cached_tokens(self) -> int: ...


@contextmanager
def llm_span(task: str, model: str, reasoning_effort: str, text: str) -> Iterator[LLMSpan]:
    """One span per model call, named after the task, inside the current tool's trace.

    The text the model reads (a CV, a profile answer, a pasted posting, a letter) is sent only
    with `OBS_CAPTURE_PII`: a task cannot know whether its input is public, since the same
    extraction reads Get on Board's postings and the ones a user pasted. An error is recorded
    and raised again outside the span block, as in `observed_tool`."""
    if not tracing_on():
        yield LLMSpan()
        return
    failure: Exception | None = None
    with opik.start_as_current_span(
        task,
        type="llm",
        model=model,
        provider="openai",
        input={"text": text} if _options.capture_pii else None,
    ) as span:
        # Set on the span itself: the SDK keeps a `metadata=` argument only if nothing else
        # wrote metadata by the end, and `used` does.
        span.metadata = {"reasoning_effort": reasoning_effort}
        try:
            yield LLMSpan(span)
        except Exception as error:
            failure = error
            span.error_info = _error_info(error)
    if failure is not None:
        raise failure
