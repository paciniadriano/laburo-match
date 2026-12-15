"""The server as production runs it, over real HTTP (ASGI), with Descope replaced by fixed
tokens: FastMCP verifies them the way it verifies Descope's. Shared by the auth and usage-limit
tests."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from pydantic import AnyHttpUrl, SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.applications import Starlette

from src.config.settings import Settings
from src.server import create_mcp_server, http_options

BASE_URL = "https://laburo.example.com"
PRODUCTION = Settings.from_env_file(None).model_copy(
    update={
        "app_env": "production",
        "public_base_url": BASE_URL,
        "descope_config_url": "https://api.descope.com/v1/apps/agentic/P1/M1/.well-known/openid-configuration",
        "upload_signing_secret": SecretStr("auth-test-secret"),
    }
)
TOKENS = {
    "ana-token": {"client_id": "claude-desktop", "sub": "U-ana", "email": "ana@example.com"},
    "beto-token": {"client_id": "claude-code", "sub": "U-beto"},
}


def fixed_tokens() -> RemoteAuthProvider:
    """Descope's role with two known tokens: FastMCP verifies them the same way."""
    return RemoteAuthProvider(
        token_verifier=StaticTokenVerifier(TOKENS),
        authorization_servers=[AnyHttpUrl("https://auth.example.com")],
        base_url=BASE_URL,
    )


@asynccontextmanager
async def serve(engine: AsyncEngine, settings: Settings = PRODUCTION) -> AsyncIterator[Starlette]:
    """The app as production serves it. Opened inside each test, like the /upload tests: the
    lifespan's cancel scopes must be entered and left by the same task."""
    server = create_mcp_server(settings, engine=engine, sources=[], auth=fixed_tokens())
    app = server.http_app(**http_options(settings))
    async with app.router.lifespan_context(app):
        yield app


def plain_http(app: Starlette, **options: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL, **options)


def mcp(app: Starlette, token: str) -> Client:
    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
        auth: httpx.Auth | None = None,
        **options: Any,  # the SDK also passes follow_redirects
    ) -> httpx.AsyncClient:
        return plain_http(app, headers=headers, timeout=timeout, auth=auth, **options)

    transport = StreamableHttpTransport(f"{BASE_URL}/mcp", auth=token, httpx_client_factory=factory)
    return Client(transport)
