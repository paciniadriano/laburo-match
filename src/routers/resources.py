"""The MCP contract of the resources: what a user can attach to a conversation. No logic here.

Resources are chosen by the host or the user and unevenly supported, so everything the model
must read also exists as a tool; these are for hosts that let the user attach context.
"""

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ResourceError

from src.core import clock
from src.resources.job import read_job_resource
from src.resources.pipeline import read_pipeline_resource
from src.resources.profile import read_profile_resource
from src.routers.context import app_state, user_session
from src.routers.error_mapping import maps_domain_errors


def register_mcp_resources(mcp: FastMCP) -> None:
    async def profile(ctx: Context) -> str:
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            return (await read_profile_resource(session, user_id)).model_dump_json()

    async def pipeline(ctx: Context) -> str:
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            return (await read_pipeline_resource(session, user_id)).model_dump_json()

    async def job(job_id: str, ctx: Context) -> str:
        state = app_state(ctx)
        async with user_session(state) as (session, user_id):
            return await read_job_resource(session, state.sources, user_id, job_id, clock.now())

    mcp.resource(
        "profile://me",
        name="profile",
        title="My profile",
        description="Your profile as you confirmed it and what your CV shows. No contact data.",
        mime_type="application/json",
    )(maps_domain_errors(profile, raising=ResourceError))
    mcp.resource(
        "pipeline://me",
        name="pipeline",
        title="My applications",
        description="How many jobs you saved, applied to and discarded, and the saved and "
        "applied ones by title, the latest first.",
        mime_type="application/json",
    )(maps_domain_errors(pipeline, raising=ResourceError))
    mcp.resource(
        "jobs://{job_id}",
        name="job",
        title="Job posting",
        description="One job as its source gave it: link, apply email and the posting text.",
        mime_type="text/markdown",
    )(maps_domain_errors(job, raising=ResourceError))
