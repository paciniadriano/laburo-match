"""`/prompt` in the terminal client, against the real server in memory: the recipe reaches the
agent as the user's message and the upload link is printed by the program, not the model."""

from fastmcp import Client
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from client.agent import run_turn
from client.display import show_tool_result
from client.main import resolve_prompt_command
from client.prompts import prompt_names, prompt_text
from src.config.settings import Settings
from src.prompts.workflow import setup_profile_prompt
from src.server import create_mcp_server
from tests.fakes.fake_chat_model import ScriptedChatModel, call

Sessions = async_sessionmaker[AsyncSession]
SETTINGS = Settings.from_env_file(None).model_copy(
    update={"upload_signing_secret": SecretStr("client-prompt-secret")}
)


def _policy(history: list[BaseMessage]) -> AIMessage:
    """What the recipe's step 1 asks: call build_profile, then pass the link on."""
    if not isinstance(history[-1], ToolMessage):
        return call("build_profile", "c1")
    return AIMessage(content="Upload your CV with that link and tell me when it is done.")


async def test_the_client_lists_and_reads_the_servers_prompt(
    engine: AsyncEngine, committed_sessions: Sessions
):
    async with Client(create_mcp_server(SETTINGS, engine=engine, sources=[])) as mcp:
        assert "setup_profile" in await prompt_names(mcp)
        assert await prompt_text(mcp, "setup_profile") == setup_profile_prompt()


async def test_an_unknown_prompt_name_lists_the_available_ones(
    engine: AsyncEngine, committed_sessions: Sessions, capsys
):
    async with Client(create_mcp_server(SETTINGS, engine=engine, sources=[])) as mcp:
        assert await resolve_prompt_command(mcp, "/prompt nope") == ""
        assert await resolve_prompt_command(mcp, "/prompt") == ""
    assert "Available: " in capsys.readouterr().out


async def test_running_setup_profile_prints_the_upload_link(
    engine: AsyncEngine, committed_sessions: Sessions
):
    printed: list[str] = []
    model = ScriptedChatModel(_policy)
    history: list[BaseMessage] = [SystemMessage("rules")]

    async with Client(create_mcp_server(SETTINGS, engine=engine, sources=[])) as mcp:
        text = await resolve_prompt_command(mcp, "/prompt setup_profile")
        answer = await run_turn(
            model,
            mcp,
            history,
            text,
            lambda name, result: show_tool_result(name, result, printed.append),
        )

    assert history[1].content == setup_profile_prompt()  # the recipe is the user's turn
    assert answer.startswith("Upload your CV")
    assert len(printed) == 1
    assert "http://localhost:8000/upload#t=" in printed[0]
    assert "15 minutes" in printed[0]
