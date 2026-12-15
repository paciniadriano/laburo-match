"""One Opik trace per tool call: what it keeps, what it never sends, and its thread."""

import pytest
from fastmcp.exceptions import ToolError
from opik.api_objects.local_recording import _LocalRecordingHandle
from pydantic import BaseModel

from src.core.observability import name_trace_thread, observed_tool
from src.core.security import LOCAL_SUBJECT, user_hash
from tests.fakes.opik_recorder import recording_traces


class _Found(BaseModel):
    run_id: str
    note: str


async def _search(ctx: object, query: str, page: int = 1) -> _Found:
    return _Found(run_id="run-1", note=f"found {query}")


async def _screen(ctx: object, run_id: str) -> str:
    return "screened"


async def test_without_tracing_the_tool_just_runs():
    assert await observed_tool("search_jobs", _search)(ctx=None, query="React") == _Found(
        run_id="run-1", note="found React"
    )


async def test_a_trace_keeps_ids_and_numbers_never_the_users_words(
    opik_traces: _LocalRecordingHandle,
):
    await observed_tool("search_jobs", _search)(ctx="context", query="my secret text", page=2)

    (trace,) = opik_traces.trace_trees
    assert trace.name == "search_jobs"
    assert trace.input == {"page": 2}  # neither the text nor the MCP context
    assert trace.output is None  # results carry profile data, cards and letters
    assert trace.metadata == {
        "tool": "search_jobs",
        "user": user_hash(LOCAL_SUBJECT, "test-secret"),
    }
    assert trace.thread_id == "run-1"  # the run search_jobs created


async def test_the_rounds_of_a_search_share_its_thread(opik_traces: _LocalRecordingHandle):
    await observed_tool("screen_batch", _screen)(ctx=None, run_id="run-1")

    (trace,) = opik_traces.trace_trees
    assert (trace.input, trace.thread_id) == ({"run_id": "run-1"}, "run-1")


async def test_a_draft_names_its_own_thread(opik_traces: _LocalRecordingHandle):
    async def _draft(ctx: object, job_id: str) -> str:
        name_trace_thread("draft-7")
        return "letter"

    await observed_tool("draft_application", _draft)(ctx=None, job_id="job-3")

    (trace,) = opik_traces.trace_trees
    assert (trace.input, trace.thread_id) == ({"job_id": "job-3"}, "draft-7")


async def test_with_pii_capture_the_whole_call_is_kept():
    with recording_traces(capture_pii=True) as recorded:
        await observed_tool("search_jobs", _search)(ctx="context", query="React")

        (trace,) = recorded.trace_trees
    assert trace.input == {"query": "React"}
    assert trace.output == {"run_id": "run-1", "note": "found React"}


async def test_a_domain_error_keeps_its_code_and_message(opik_traces: _LocalRecordingHandle):
    async def _missing(ctx: object, job_id: str) -> str:
        raise ToolError("[JOB_NOT_FOUND] Pass the job_id from the card, not its position.")

    with pytest.raises(ToolError, match="JOB_NOT_FOUND"):
        await observed_tool("explain_match", _missing)(ctx=None, job_id="3")

    (trace,) = opik_traces.trace_trees
    assert trace.metadata is not None and trace.metadata["error_code"] == "JOB_NOT_FOUND"
    assert trace.error_info is not None
    assert trace.error_info.get("message", "").startswith("[JOB_NOT_FOUND]")


async def test_any_other_error_is_masked(opik_traces: _LocalRecordingHandle):
    async def _crash(ctx: object, job_id: str) -> str:
        raise ValueError("Jane Doe's CV could not be parsed")

    with pytest.raises(ValueError):
        await observed_tool("explain_match", _crash)(ctx=None, job_id="3")

    (trace,) = opik_traces.trace_trees
    assert trace.metadata is not None and trace.metadata["error_code"] == "INTERNAL"
    assert trace.error_info == {
        "exception_type": "ValueError",
        "message": "masked",
        "traceback": "",
    }


def test_a_user_appears_as_a_stable_hash_that_only_the_secret_links_back():
    first = user_hash("auth0|jane@example.com", "secret")

    assert first == user_hash("auth0|jane@example.com", "secret")  # one user, one hash
    assert first != user_hash("auth0|jane@example.com", "another")
    assert "jane" not in first and len(first) == 16
