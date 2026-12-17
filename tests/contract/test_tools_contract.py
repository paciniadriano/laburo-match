"""What a host sees of the server: tool names, hints and input schemas. No database needed."""

import json
from typing import Any

import pytest
from fastmcp import Client
from mcp.types import Tool

from client.display import tool_status
from src.config.settings import Settings
from src.server import create_mcp_server

EXPECTED_TOOLS = {
    "build_profile",
    "delete_my_data",
    "update_profile",
    "search_jobs",
    "screen_batch",
    "list_jobs",
    "explain_match",
    "ask_posting",
    "ask_jobs",
    "analyze_posting",
    "record_decision",
    "draft_application",
    "get_workflow_instructions",
}


@pytest.fixture
async def tools() -> dict[str, Tool]:
    server = create_mcp_server(Settings.from_env_file(None), sources=[])
    async with Client(server) as client:
        return {tool.name: tool for tool in await client.list_tools()}


async def test_the_server_offers_exactly_the_tools_of_this_phase(tools: dict[str, Tool]):
    assert set(tools) == EXPECTED_TOOLS


async def test_every_tool_says_all_four_hints_explicitly(tools: dict[str, Tool]):
    for tool in tools.values():
        assert tool.annotations is not None, tool.name
        hints = tool.annotations
        for hint in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert getattr(hints, hint) is not None, f"{tool.name} does not set {hint}"


async def test_hints_describe_what_each_tool_really_does(tools: dict[str, Tool]):
    search, screen = tools["search_jobs"].annotations, tools["screen_batch"].annotations
    assert search is not None and screen is not None
    assert search.openWorldHint is True  # it asks external sources
    assert screen.idempotentHint is True  # repeating a call never redoes finished work
    assert not (search.destructiveHint or screen.destructiveHint)
    listing = tools["list_jobs"].annotations
    assert listing is not None and listing.readOnlyHint is True  # it never changes a verdict
    profile = tools["build_profile"].annotations
    assert profile is not None and profile.idempotentHint is True  # a CV is never read twice
    assert not profile.destructiveHint
    update = tools["update_profile"].annotations
    assert update is not None and update.readOnlyHint is False  # applying writes the profile
    assert update.idempotentHint is False  # a preview applies once
    explain = tools["explain_match"].annotations
    assert explain is not None and explain.readOnlyHint is False  # may judge a stale job again
    assert explain.openWorldHint is True and not explain.destructiveHint
    ask = tools["ask_posting"].annotations
    assert ask is not None and ask.readOnlyHint is True  # it answers, it changes nothing
    assert "Computrabajo" in (tools["analyze_posting"].description or "")  # the single list
    paste = tools["analyze_posting"].annotations
    assert paste is not None and paste.openWorldHint is False  # it never opens the link
    assert paste.idempotentHint is True  # the same text is the same job
    decision = tools["record_decision"].annotations
    assert decision is not None and decision.readOnlyHint is False
    assert decision.idempotentHint is True  # a retried call leaves the same record
    assert decision.openWorldHint is False  # it never asks the source
    draft = tools["draft_application"].annotations
    assert draft is not None and draft.readOnlyHint is False
    assert draft.idempotentHint is False  # each round of changes writes a new version


async def test_update_profile_applies_only_by_change_id(tools: dict[str, Tool]):
    schema = tools["update_profile"].inputSchema
    assert set(schema["properties"]) == {"change", "apply", "change_id"}
    assert schema.get("required", []) == []  # every parameter has a default


async def test_every_tool_has_a_description_for_the_model(tools: dict[str, Tool]):
    for tool in tools.values():
        assert tool.description and len(tool.description) > 40, tool.name


def _complex_keywords(schema: Any) -> list[str]:
    """Union keywords anywhere in a schema: they are what `Optional` and `|` produce."""
    found: list[str] = []
    if isinstance(schema, dict):
        found += [key for key in ("anyOf", "oneOf", "allOf") if key in schema]
        for value in schema.values():
            found += _complex_keywords(value)
    elif isinstance(schema, list):
        for item in schema:
            found += _complex_keywords(item)
    return found


async def test_input_schemas_use_simple_types_only(tools: dict[str, Tool]):
    """Hosts handle `anyOf` badly, so inputs are plain `str`, `int`, `bool`, lists, literals."""
    for tool in tools.values():
        assert _complex_keywords(tool.inputSchema) == [], tool.name
        for name, prop in tool.inputSchema["properties"].items():
            assert prop.get("type") in {"string", "integer", "boolean", "array"}, (tool.name, name)


async def test_the_caller_cannot_choose_the_user(tools: dict[str, Tool]):
    for tool in tools.values():
        assert "user_id" not in tool.inputSchema["properties"], tool.name


async def test_tools_do_not_expose_context_or_internal_parameters(tools: dict[str, Tool]):
    assert set(tools["search_jobs"].inputSchema["properties"]) == {"max_new"}
    assert set(tools["screen_batch"].inputSchema["properties"]) == {"run_id"}
    assert tools["screen_batch"].inputSchema["required"] == ["run_id"]
    assert set(tools["list_jobs"].inputSchema["properties"]) == {"status", "limit", "after"}
    decision = tools["record_decision"].inputSchema
    assert decision["properties"]["status"]["enum"] == ["saved", "archived", "applied"]
    assert decision["required"] == ["job_ids", "status"]
    assert decision["properties"]["job_ids"]["type"] == "array"


async def test_list_jobs_offers_the_review_list_by_default_and_one_list_per_decision(
    tools: dict[str, Tool],
):
    status = tools["list_jobs"].inputSchema["properties"]["status"]
    assert status["enum"] == ["to_review", "saved", "applied", "archived", "filtered"]
    assert status["default"] == "to_review"


async def test_tools_declare_a_typed_output(tools: dict[str, Tool]):
    for tool in tools.values():
        assert tool.outputSchema is not None, tool.name
        json.dumps(tool.outputSchema)  # serializable: what the host receives


async def test_the_terminal_client_says_in_words_what_every_tool_is_doing(tools: dict[str, Tool]):
    unnamed = [name for name in tools if tool_status(name) == f"· {name}…"]
    assert unnamed == []  # a new tool needs its line in client/display.py
