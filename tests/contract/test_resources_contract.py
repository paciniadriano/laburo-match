"""What a host sees of the resources: URIs and MIME types. No database needed."""

from fastmcp import Client

from src.config.settings import Settings
from src.server import create_mcp_server


async def test_the_server_offers_the_resources_of_this_phase():
    server = create_mcp_server(Settings.from_env_file(None), sources=[])
    async with Client(server) as client:
        fixed = {str(r.uri): r.mimeType for r in await client.list_resources()}
        templates = {t.uriTemplate: t.mimeType for t in await client.list_resource_templates()}

    assert fixed == {"profile://me": "application/json", "pipeline://me": "application/json"}
    assert templates == {"jobs://{job_id}": "text/markdown"}
