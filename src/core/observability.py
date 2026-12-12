"""Opik tracing: on only when `OPIK_API_KEY` is set, a no-op otherwise.

The Opik SDK traces by default and would try to send to its cloud even without a key, so this
module turns it off as soon as it is imported; only `setup_tracing` turns it on. The server,
tests, CI and a user without an Opik account then run the same code with no network traffic.
(Its own error reporting and analytics are switched off in `src/__init__.py`.)

The configuration goes into the SDK's in-memory session config, never into `~/.opik.config`:
the key stays where every other secret is, in the `.env` outside the repository.

One trace per tool call (`traced_tool`). Calls that belong to one story share a thread: a
search's rounds by `run_id`, a draft's calls by `draft_id` (`name_trace_thread`). The LLM
calls inside become spans of that trace because the SDK keeps the current trace in a context
variable, which every task `asyncio.gather` starts copies.
"""

import functools
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, cast

import opik
from opik.config import update_session_config
from opik.tracing_runtime_config import is_tracing_active, set_tracing_active
from opik.types import ErrorInfoDict
from pydantic import BaseModel

from src.config.settings import Settings
from src.core.security import current_subject, user_hash

set_tracing_active(False)  # off until `setup_tracing` finds a key


@dataclass(frozen=True)
class _Options:
    capture_pii: bool = False  # OBS_CAPTURE_PII: tool arguments and results in full
    user_key: str = ""  # the secret behind the user's hash


_options = _Options()  # process-wide configuration, like the SDK's own; set at startup

# Without PII capture a trace keeps only the arguments that cannot carry the user's words.
_THREAD_FIELD = "run_id"
_ERROR_CODE = re.compile(r"^\[([A-Z_]+)\]")


def setup_tracing(settings: Settings, project: str = "") -> bool:
    """Send traces to Opik when there is a key; True when tracing is on.

    `project` overrides the settings' one (the evals trace to their own project), and with
    neither the environment names it, so local runs never mix with production's."""
    global _options
    key = settings.opik_api_key.get_secret_value()
    if not key:
        set_tracing_active(False)
        return False
    _options = _Options(
        capture_pii=settings.obs_capture_pii,
        user_key=settings.upload_signing_secret.get_secret_value(),
    )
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


def name_trace_thread(thread: object) -> None:
    """Put the current tool call in the thread `thread` (a draft's id: its result carries only
    the job's). No-op without tracing."""
    if tracing_on():
        opik.update_current_trace(thread_id=str(thread))


def traced_tool[F: Callable[..., Awaitable[Any]]](name: str, tool: F) -> F:
    """One Opik trace per call of `tool`, named as the host sees it.

    Errors are recorded and raised again outside the trace block: the SDK logs a whole
    traceback for any exception raised inside it, and a domain error such as JOB_NOT_FOUND is
    an ordinary answer, not a crash."""

    @functools.wraps(tool)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not tracing_on():
            return await tool(*args, **kwargs)
        failure: Exception | None = None
        result: Any = None
        metadata = {"tool": name, "user": user_hash(current_subject(), _options.user_key)}
        with opik.start_as_current_trace(name, input=_traced_input(kwargs)) as trace:
            try:
                result = await tool(*args, **kwargs)
            except Exception as error:
                failure = error
                trace.error_info = _error_info(error)
                metadata["error_code"] = _error_code(error)
            else:
                trace.output = _traced_output(result)
            trace.metadata = metadata
            trace.thread_id = trace.thread_id or _thread_id(kwargs, result)
        if failure is not None:
            raise failure
        return result

    return cast(F, wrapper)  # same signature (`wraps`), which is what FastMCP reads


def _traced_input(arguments: Mapping[str, Any]) -> dict[str, Any]:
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


def _error_code(error: Exception) -> str:
    """The stable code of a domain error ("[JOB_NOT_FOUND] …"); anything else is internal."""
    found = _ERROR_CODE.match(str(error))
    return found.group(1) if found else "INTERNAL"


def _error_info(error: Exception) -> ErrorInfoDict:
    """A domain error's message is ours and meant for the user; any other, and any traceback,
    may quote data (the server log keeps the full one)."""
    code = _error_code(error)
    message = str(error) if code != "INTERNAL" else "masked"
    return {"exception_type": type(error).__name__, "message": message, "traceback": ""}
