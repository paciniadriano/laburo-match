"""What a host sees of the prompts: names and texts. No database needed."""

from fastmcp import Client
from mcp.types import TextContent

from src.config.settings import Settings
from src.prompts import fragments
from src.prompts.workflow import server_instructions
from src.server import create_mcp_server


def _server():
    return create_mcp_server(Settings.from_env_file(None), sources=[])


async def _setup_profile_text() -> str:
    async with Client(_server()) as client:
        result = await client.get_prompt("setup_profile")
    (message,) = result.messages
    assert message.role == "user"
    assert isinstance(message.content, TextContent)
    return message.content.text


async def test_the_server_offers_the_prompts_of_this_phase():
    async with Client(_server()) as client:
        prompts = {prompt.name: prompt for prompt in await client.list_prompts()}

    assert set(prompts) == {"setup_profile"}
    assert prompts["setup_profile"].arguments in (None, [])  # the user just picks it


async def test_setup_profile_stops_twice_for_the_user():
    text = await _setup_profile_text()

    assert text.count("STOP.") == 2
    # Answer first, preview second, apply last: the stops sit between them.
    first_stop = text.index("STOP.")
    second_stop = text.index("STOP.", first_stop + 1)
    assert text.index("build_profile") < first_stop < text.index("update_profile")
    assert text.index("update_profile") < second_stop < text.index("apply=true")


async def test_prompt_and_instructions_share_the_same_rules():
    text = await _setup_profile_text()
    instructions = server_instructions()

    for rule in fragments.HOST_RULES:
        assert rule in text
        assert rule in instructions


def test_the_instructions_stay_short():
    assert len(server_instructions().splitlines()) <= 8
