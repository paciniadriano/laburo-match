"""What a host sees when it calls the job tools wrongly: `[CODE] message`, through MCP itself."""

from typing import Any

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.config.settings import Settings
from src.server import create_mcp_server
from tests.factories import queue_run

SETTINGS = Settings.from_env_file(None)


@pytest.mark.parametrize(
    ("tool", "arguments", "expected"),
    [
        ("explain_match", {"job_id": "3"}, "[JOB_NOT_FOUND] Job not found. Pass the job_id"),
        ("ask_posting", {"job_id": "3", "question": "Salary?"}, "[JOB_NOT_FOUND]"),
        ("ask_posting", {"job_id": "3", "question": " "}, "[QUESTION_REQUIRED]"),
        ("record_decision", {"job_ids": ["3"], "status": "saved"}, "[JOB_NOT_FOUND]"),
        ("analyze_posting", {"text": "https://www.linkedin.com/jobs/view/1"}, "[INVALID_INPUT]"),
        ("analyze_posting", {"text": "A role", "url": "javascript:x"}, "[INVALID_INPUT]"),
    ],
)
async def test_a_wrong_call_gets_a_stable_code_and_a_message_to_act_on(
    engine: AsyncEngine,
    committed_sessions: async_sessionmaker[AsyncSession],
    tool: str,
    arguments: dict[str, Any],
    expected: str,
):
    await queue_run(committed_sessions, 0)  # the local user, with a complete profile
    async with Client(create_mcp_server(SETTINGS, engine=engine, sources=[])) as client:
        with pytest.raises(ToolError) as caught:
            await client.call_tool(tool, arguments)

    assert str(caught.value).startswith(expected)
