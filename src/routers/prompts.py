"""The MCP contract of the prompts: user-chosen recipes the host inserts into the chat.

A prompt runs nothing itself: it gives the host's model the whole flow, in order, with the
places where it must stop for the user. The texts live in `src/prompts`; nothing here.
"""

from fastmcp import FastMCP

from src.prompts.workflow import review_jobs_prompt, setup_profile_prompt


def register_mcp_prompts(mcp: FastMCP) -> None:
    @mcp.prompt(
        name="setup_profile",
        title="Set up my profile",
        description="Upload your CV, review what it shows, answer a few questions and confirm.",
    )
    def setup_profile() -> str:
        return setup_profile_prompt()

    @mcp.prompt(
        name="review_jobs",
        title="Find and review jobs",
        description="Search, see which jobs you can apply to and how well you fit, and ask.",
    )
    def review_jobs() -> str:
        return review_jobs_prompt()
