"""MCP prompts from the terminal: `/prompt setup_profile` asks the server for the recipe and
hands it to the agent as the user's message, the way a host's slash command does."""

from fastmcp import Client
from mcp.types import TextContent


async def prompt_names(mcp: Client) -> list[str]:
    return [prompt.name for prompt in await mcp.list_prompts()]


async def prompt_text(mcp: Client, name: str) -> str:
    """The text of a server prompt. Our prompts take no arguments and answer with text only."""
    result = await mcp.get_prompt(name)
    return "\n".join(
        message.content.text
        for message in result.messages
        if isinstance(message.content, TextContent)
    )
